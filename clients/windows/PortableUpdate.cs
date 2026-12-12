using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;

internal static class PortableUpdate
{
    internal const string App = "Inventory.Build.exe";
    internal const string Helper = "Inventory.Update.exe";
    internal const string Marker = "portable-update.version";
    internal const string ReadyEvent = "PARTS_READY_UPDATE_EVENT";
    internal const long MaxDownload = 100 * 1024 * 1024;
    internal const string Service = "service\\Inventory.LocalService.exe";
    private const string Source = "https://raw.githubusercontent.com/2518245269/Parts-Ready/refs/heads/codex/windows-updates/versions/";
    private static readonly Regex VersionPattern = new Regex(@"\A(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\z");

    internal static string DataDirectory
    {
        get
        {
            return Path.GetFullPath(Environment.GetEnvironmentVariable("INVENTORY_LOCAL_STATE") ??
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ComponentInventory"));
        }
    }

    internal static string Database
    {
        get { return Path.GetFullPath(Environment.GetEnvironmentVariable("INVENTORY_DB") ?? Path.Combine(DataDirectory, "data", "inventory.sqlite3")); }
    }

    internal static int ServicePort
    {
        get
        {
            int port;
            return Int32.TryParse(Environment.GetEnvironmentVariable("INVENTORY_LOCAL_PORT"), out port) &&
                port > 0 && port <= 65535 ? port : 8766;
        }
    }

    internal static async Task<bool> ServiceListening(int port)
    {
        using (var client = new TcpClient())
        {
            try
            {
                Task connection = client.ConnectAsync("127.0.0.1", port);
                if (await Task.WhenAny(connection, Task.Delay(400)).ConfigureAwait(false) != connection) return false;
                await connection.ConfigureAwait(false);
                return client.Connected;
            }
            catch (SocketException) { return false; }
        }
    }

    private static bool Within(string path, string directory)
    {
        return String.Equals(path, directory, StringComparison.OrdinalIgnoreCase) ||
            path.StartsWith(directory + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase);
    }

    internal static bool Supported(string directory)
    {
        if (Directory.GetParent(directory) == null ||
            (File.GetAttributes(directory) & FileAttributes.ReparsePoint) != 0 ||
            Within(Database, directory) || Within(DataDirectory, directory) ||
            File.Exists(Path.Combine(directory, "development-legacy-database.txt"))) return false;
        string profile = Environment.GetEnvironmentVariable("WEBVIEW2_USER_DATA_FOLDER");
        if (String.IsNullOrEmpty(profile)) profile = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ComponentInventory", "WebView2");
        if (Within(Path.GetFullPath(profile), directory)) return false;
        return File.Exists(Path.Combine(directory, Marker)) && File.Exists(Path.Combine(directory, Helper)) &&
            File.Exists(Path.Combine(directory, Service));
    }

    internal static string TransactionDirectory(string directory)
    {
        return Path.Combine(Path.GetDirectoryName(directory), ".parts-ready-update-" + Guid.NewGuid().ToString("N"));
    }

    internal static string InstanceName(string directory)
    {
        using (var sha = SHA256.Create())
        {
            string path = Path.GetFullPath(directory).TrimEnd(Path.DirectorySeparatorChar).ToUpperInvariant();
            return "Local\\PartsReady-" + BitConverter.ToString(sha.ComputeHash(Encoding.UTF8.GetBytes(path)));
        }
    }

    internal static async Task Prepare(string directory, string working, string command)
    {
        string[] fields = command.Split(':');
        long size;
        string current = File.ReadAllText(Path.Combine(directory, Marker)).Trim();
        if (fields.Length != 4 || !VersionPattern.IsMatch(fields[1]) || !VersionPattern.IsMatch(current) ||
            new Version(fields[1]) <= new Version(current) || !Int64.TryParse(fields[2], out size) ||
            size < 1 || size > MaxDownload || !Regex.IsMatch(fields[3], @"\A[0-9a-f]{64}\z"))
            throw new InvalidDataException("更新清单无效或版本过旧。");
        string version = fields[1];
        string url = Source + version + "/ComponentInventory-" + version + "-windows-x64.zip";
        string zip = Path.Combine(working, "package.zip");
        Directory.CreateDirectory(working);
        ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
        using (var handler = new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false })
        using (var client = new HttpClient(handler) { Timeout = TimeSpan.FromMinutes(3) })
        using (var timeout = new System.Threading.CancellationTokenSource(TimeSpan.FromMinutes(3)))
        using (var response = await client.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, timeout.Token).ConfigureAwait(false))
        {
            response.EnsureSuccessStatusCode();
            using (var input = await response.Content.ReadAsStreamAsync().ConfigureAwait(false))
            using (var output = File.Create(zip))
            {
                long total = 0;
                byte[] buffer = new byte[81920];
                int read;
                while ((read = await input.ReadAsync(buffer, 0, buffer.Length, timeout.Token).ConfigureAwait(false)) > 0)
                {
                    total += read;
                    if (total > size) throw new InvalidDataException("更新文件超过清单大小。");
                    await output.WriteAsync(buffer, 0, read, timeout.Token).ConfigureAwait(false);
                }
                if (total != size) throw new InvalidDataException("更新文件大小与清单不符。");
            }
        }
        await Task.Run(() =>
        {
            using (var hash = SHA256.Create())
            using (var input = File.OpenRead(zip))
            {
                if (BitConverter.ToString(hash.ComputeHash(input)).Replace("-", "").ToLowerInvariant() != fields[3])
                    throw new InvalidDataException("更新文件 SHA-256 校验失败。");
            }
            string staged = Path.Combine(working, "new");
            Extract(zip, staged, version);
            File.Delete(zip);
            File.Copy(Path.Combine(directory, Helper), Path.Combine(working, Helper));
        }).ConfigureAwait(false);
    }

    internal static void Extract(string zip, string destination, string version)
    {
        long remaining = 512L * 1024 * 1024;
        Directory.CreateDirectory(destination);
        using (var archive = ZipFile.OpenRead(zip))
        {
            if (archive.Entries.Count > 20000) throw new InvalidDataException("更新包文件过多。");
            foreach (var entry in archive.Entries)
            {
                string[] parts = entry.FullName.Replace('\\', '/').TrimEnd('/').Split('/');
                if (parts.Any(p => p.Length == 0 || p.EndsWith(".") || p.EndsWith(" ") ||
                    p.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 ||
                    Regex.IsMatch(p, @"\A(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(\.|\z)", RegexOptions.IgnoreCase)))
                    throw new InvalidDataException("更新包包含无效路径。");
                string target = Path.Combine(destination, String.Join(Path.DirectorySeparatorChar.ToString(), parts));
                if (entry.Name.Length == 0)
                {
                    Directory.CreateDirectory(target);
                    continue;
                }
                remaining -= entry.Length;
                if (remaining < 0) throw new InvalidDataException("更新包解压大小超过限制。");
                Directory.CreateDirectory(Path.GetDirectoryName(target));
                entry.ExtractToFile(target, false);
            }
        }
        if (!Supported(destination) || !File.Exists(Path.Combine(destination, App)) ||
            !File.Exists(Path.Combine(destination, "wwwroot", "index.html")) ||
            File.ReadAllText(Path.Combine(destination, Marker)).Trim() != version)
            throw new InvalidDataException("更新包缺少便携版组件或版本号不符。");
    }

    internal static ProcessStartInfo StartInfo(string exe, string arguments)
    {
        return new ProcessStartInfo(exe, arguments) {
            UseShellExecute = false, WorkingDirectory = Path.GetDirectoryName(Path.GetDirectoryName(exe))
        };
    }

    internal static string Quote(string path) { return "\"" + path + "\""; }
}
