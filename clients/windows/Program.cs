using System;
using System.Drawing;
using System.Diagnostics;
using System.IO;
using System.Net.Sockets;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal static class Program
{
    [STAThread]
    private static void Main()
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new InventoryWindow());
    }
}

internal sealed class InventoryWindow : Form
{
    private const string AppHost = "inventory.localhost";
    private readonly WebView2 webView = new WebView2 { Dock = DockStyle.Fill };
    private readonly string legacyDatabase = ReadLegacyDatabase();

    private static string ReadLegacyDatabase()
    {
        string setting = Path.Combine(AppContext.BaseDirectory, "development-legacy-database.txt");
        return File.Exists(setting) ? File.ReadAllText(setting).Trim() : null;
    }

    public InventoryWindow()
    {
        Text = "元件库存与选型助手";
        ClientSize = new Size(920, 720);
        MinimumSize = new Size(400, 520);
        Controls.Add(webView);
        Shown += InitializeWebView;
    }

    private async void InitializeWebView(object sender, EventArgs e)
    {
        try
        {
            bool development = !String.IsNullOrEmpty(legacyDatabase);
            await StartLocalService(development ? 8767 : 8766);
            if (development && File.Exists(legacyDatabase))
                await StartLocalService(8768, legacyDatabase);
            string profileDirectory = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "ComponentInventory", "WebView2");
            CoreWebView2Environment environment = await CoreWebView2Environment.CreateAsync(
                userDataFolder: profileDirectory);
            if (IsDisposed) return;
            await webView.EnsureCoreWebView2Async(environment);
            if (IsDisposed) return;

            CoreWebView2 core = webView.CoreWebView2;
            if (development)
            {
                await core.AddScriptToExecuteOnDocumentCreatedAsync(
                    "if (location.origin === 'https://inventory.localhost') window.inventoryDevelopment = true;");
            }
            core.SetVirtualHostNameToFolderMapping(
                AppHost, Path.Combine(AppContext.BaseDirectory, "wwwroot"),
                CoreWebView2HostResourceAccessKind.Deny);
            core.NavigationStarting += (source, navigation) =>
            {
                Uri target;
                navigation.Cancel = !Uri.TryCreate(navigation.Uri, UriKind.Absolute, out target)
                    || target.Scheme != Uri.UriSchemeHttps || target.Host != AppHost;
            };
            core.NewWindowRequested += (source, request) =>
            {
                request.Handled = true;
                Uri target;
                if (request.IsUserInitiated && Uri.TryCreate(request.Uri, UriKind.Absolute, out target)
                    && (target.Scheme == Uri.UriSchemeHttps || target.Scheme == Uri.UriSchemeHttp)
                    && String.IsNullOrEmpty(target.UserInfo) && target.Host != AppHost)
                {
                    try
                    {
                        Process.Start(new ProcessStartInfo(target.AbsoluteUri) { UseShellExecute = true });
                    }
                    catch (Exception error)
                    {
                        MessageBox.Show(this, "无法打开浏览器。\n\n" + error.Message, Text,
                            MessageBoxButtons.OK, MessageBoxIcon.Error);
                    }
                }
            };
            core.Navigate("https://" + AppHost + "/index.html");
        }
        catch (Exception error)
        {
            if (IsDisposed) return;
            MessageBox.Show(this, "无法启动应用。请检查 WebView2 Runtime。\n\n" + error.Message,
                Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
            Close();
        }
    }

    private static async Task<bool> LocalServiceListening(int port)
    {
        using (TcpClient client = new TcpClient())
        {
            try
            {
                Task connection = client.ConnectAsync("127.0.0.1", port);
                if (await Task.WhenAny(connection, Task.Delay(400)) != connection) return false;
                await connection;
                return client.Connected;
            }
            catch (SocketException)
            {
                return false;
            }
        }
    }

    private async Task StartLocalService(int port, string legacy = null)
    {
        string service = Path.Combine(AppContext.BaseDirectory, "service", "Inventory.LocalService.exe");
        if (!File.Exists(service) || await LocalServiceListening(port)) return;
        try
        {
            var config = new ProcessStartInfo(service)
            {
                UseShellExecute = false,
                CreateNoWindow = true,
                WindowStyle = ProcessWindowStyle.Hidden,
                WorkingDirectory = Path.GetDirectoryName(service)
            };
            config.EnvironmentVariables["INVENTORY_LOCAL_PORT"] = port.ToString();
            if (legacy != null)
            {
                config.EnvironmentVariables["INVENTORY_DB"] = legacy;
                config.EnvironmentVariables["INVENTORY_LEGACY_BACKUP"] = "1";
            }
            using (Process child = Process.Start(config))
            {
                for (int attempt = 0; attempt < 25 && !child.HasExited; attempt++)
                {
                    if (await LocalServiceListening(port)) return;
                    await Task.Delay(200);
                }
            }
        }
        catch (Exception error)
        {
            MessageBox.Show(this, "本机仓库服务启动失败。仍可配置远程仓库。\n\n" + error.Message,
                Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
    }
}
