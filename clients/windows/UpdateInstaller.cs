using System;
using System.Diagnostics;
using System.IO;
using System.Threading;
using System.Windows.Forms;

internal static class UpdateInstaller
{
    [STAThread]
    private static void Main(string[] args)
    {
        if (args.Length != 2) return;
        string directory = Path.GetFullPath(args[0]).TrimEnd(Path.DirectorySeparatorChar);
        string working = AppContext.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar);
        using (var installation = new Mutex(false, PortableUpdate.InstanceName(directory) + "-update"))
        {
            try
            {
                if (!installation.WaitOne(30000)) return;
            }
            catch (AbandonedMutexException)
            {
                // Windows transferred ownership after the previous helper exited.
            }
            try { Install(directory, working, Int32.Parse(args[1])); }
            finally { installation.ReleaseMutex(); }
        }
    }

    private static void Install(string directory, string working, int parentId)
    {
        string previous = Path.Combine(working, "previous");
        if (Path.GetDirectoryName(working) != Path.GetDirectoryName(directory) ||
            !Path.GetFileName(working).StartsWith(".parts-ready-update-", StringComparison.Ordinal) ||
            !PortableUpdate.Supported(directory)) return;
        string snapshot = Path.Combine(working, "before-update.sqlite3");
        bool swapped = false;
        bool parentExited = false;
        bool hadDatabase = false;
        try
        {
            using (var parent = FindParent(parentId, directory))
            {
                if (parent != null && !parent.WaitForExit(30000)) throw new IOException("旧版仍在运行。");
            }
            parentExited = true;
            StopService(directory);
            if (PortableUpdate.ServiceListening(PortableUpdate.ServicePort).GetAwaiter().GetResult())
                throw new IOException("本机仓库端口仍被另一个程序占用，请关闭占用程序后重试。");
            hadDatabase = File.Exists(PortableUpdate.Database);
            if (hadDatabase) RunDatabaseCommand(directory, "backup", snapshot);
            Move(directory, previous);
            Move(Path.Combine(working, "new"), directory);
            swapped = true;

            string eventName = "Local\\PartsReadyUpdate-" + Guid.NewGuid().ToString("N");
            using (var ready = new EventWaitHandle(false, EventResetMode.ManualReset, eventName))
            {
                var start = PortableUpdate.StartInfo(Path.Combine(directory, PortableUpdate.App), "");
                start.EnvironmentVariables[PortableUpdate.ReadyEvent] = eventName;
                using (var client = Process.Start(start))
                {
                    for (int attempt = 0; attempt < 60 && !client.HasExited; attempt++)
                    {
                        if (ready.WaitOne(500))
                        {
                            RetainPrevious(directory, working);
                            return;
                        }
                    }
                    if (!client.HasExited)
                    {
                        client.Kill();
                        if (!client.WaitForExit(10000)) throw new IOException("新版未能退出。");
                    }
                }
            }
            throw new IOException("新版未完成启动检查。");
        }
        catch (Exception error)
        {
            string message = "更新未完成。\n" + error.Message;
            try
            {
                if (swapped)
                {
                    StopService(directory);
                    Move(directory, Path.Combine(working, "failed"));
                }
                if (Directory.Exists(previous)) Move(previous, directory);
                if (swapped && hadDatabase) RunDatabaseCommand(directory, "restore", snapshot);
                if (swapped && !hadDatabase)
                {
                    // The tested build may have created a new database. Retain it outside the live path.
                    Directory.CreateDirectory(Path.GetDirectoryName(snapshot));
                    foreach (string suffix in new[] { "", "-wal", "-shm" })
                        if (File.Exists(PortableUpdate.Database + suffix))
                            File.Move(PortableUpdate.Database + suffix, snapshot + ".failed" + suffix);
                }
                if (parentExited) Process.Start(PortableUpdate.StartInfo(Path.Combine(directory, PortableUpdate.App), ""));
                message += "\n已保留旧版程序。";
            }
            catch (Exception recovery)
            {
                message += "\n恢复失败：" + recovery.Message + "\n更新目录：" + working + "\n数据库备份：" + snapshot;
            }
            MessageBox.Show(message, "Parts-Ready 更新", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    private const string Completed = "completed-installation.txt";

    private static void RetainPrevious(string directory, string working)
    {
        // Retention runs after the new version is ready. Cleanup errors must not roll it back.
        try
        {
            File.WriteAllText(Path.Combine(working, Completed), directory);
            foreach (string candidate in Directory.EnumerateDirectories(Path.GetDirectoryName(directory), ".parts-ready-update-*"))
            {
                if (String.Equals(candidate, working, StringComparison.OrdinalIgnoreCase)) continue;
                try { DeleteOlderBackup(candidate, directory); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
            }
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }

    private static void DeleteOlderBackup(string candidate, string directory)
    {
        const string prefix = ".parts-ready-update-";
        string name = Path.GetFileName(candidate);
        Guid sequence;
        if (!name.StartsWith(prefix, StringComparison.Ordinal) ||
            !Guid.TryParseExact(name.Substring(prefix.Length), "N", out sequence) ||
            (File.GetAttributes(candidate) & FileAttributes.ReparsePoint) != 0) return;

        string receipt = Path.Combine(candidate, Completed);
        if (!File.Exists(receipt) || (File.GetAttributes(receipt) & FileAttributes.ReparsePoint) != 0 ||
            !String.Equals(File.ReadAllText(receipt), directory, StringComparison.OrdinalIgnoreCase)) return;

        string previous = Path.Combine(candidate, "previous");
        if (Directory.Exists(previous))
        {
            if (HasReparsePoint(previous)) return;
            Directory.Delete(previous, true);
        }
        File.Delete(Path.Combine(candidate, "before-update.sqlite3"));
        File.Delete(Path.Combine(candidate, PortableUpdate.Helper));
        File.Delete(receipt);
        if (Directory.GetFileSystemEntries(candidate).Length == 0) Directory.Delete(candidate);
    }

    private static bool HasReparsePoint(string path)
    {
        FileAttributes attributes = File.GetAttributes(path);
        if ((attributes & FileAttributes.ReparsePoint) != 0) return true;
        if ((attributes & FileAttributes.Directory) == 0) return false;
        foreach (string entry in Directory.EnumerateFileSystemEntries(path))
            if (HasReparsePoint(entry)) return true;
        return false;
    }

    private static Process FindParent(int id, string directory)
    {
        Process process;
        try { process = Process.GetProcessById(id); }
        catch (ArgumentException) { return null; }
        try
        {
            if (String.Equals(process.MainModule.FileName, Path.Combine(directory, PortableUpdate.App), StringComparison.OrdinalIgnoreCase))
                return process;
        }
        catch (InvalidOperationException) { }
        process.Dispose();
        return null;
    }

    private static void StopService(string directory)
    {
        string path = Path.Combine(directory, PortableUpdate.Service);
        foreach (var process in Process.GetProcessesByName("Inventory.LocalService"))
        {
            using (process)
            {
                string file;
                try { file = process.MainModule.FileName; }
                catch (InvalidOperationException) { continue; }
                catch (System.ComponentModel.Win32Exception) { continue; }
                if (!String.Equals(path, file, StringComparison.OrdinalIgnoreCase)) continue;
                try { process.Kill(); }
                catch (InvalidOperationException) { continue; }
                if (!process.WaitForExit(10000)) throw new IOException("本机仓库服务未退出。");
            }
        }
    }

    private static void RunDatabaseCommand(string directory, string action, string snapshot)
    {
        var start = PortableUpdate.StartInfo(Path.Combine(directory, PortableUpdate.Service),
            "--update-" + action + " " + PortableUpdate.Quote(snapshot));
        using (var child = Process.Start(start))
        {
            if (!child.WaitForExit(120000))
            {
                child.Kill();
                throw new IOException("本机数据库备份或恢复超时。");
            }
            if (child.ExitCode != 0) throw new IOException("本机数据库备份或恢复失败。");
        }
    }

    private static void Move(string source, string destination)
    {
        for (int attempt = 0; ; attempt++)
        {
            try { Directory.Move(source, destination); return; }
            catch (IOException) { if (attempt == 19) throw; Thread.Sleep(250); }
            catch (UnauthorizedAccessException) { if (attempt == 19) throw; Thread.Sleep(250); }
        }
    }
}
