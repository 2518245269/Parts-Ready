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
        string previous = Path.Combine(working, "previous");
        if (Path.GetDirectoryName(working) != Path.GetDirectoryName(directory) ||
            !Path.GetFileName(working).StartsWith(".parts-ready-update-", StringComparison.Ordinal) ||
            !PortableUpdate.Supported(directory)) return;
        string snapshot = Path.Combine(PortableUpdate.DataDirectory, "backups", "before-update-" + Guid.NewGuid().ToString("N") + ".sqlite3");
        bool swapped = false;
        bool parentExited = false;
        bool hadDatabase = false;
        try
        {
            using (var parent = FindParent(Int32.Parse(args[1]), directory))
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
                        if (ready.WaitOne(500)) return;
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
