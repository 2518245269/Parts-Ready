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
            await StartLocalService(development ? 8769 : 8766);
            if (development && File.Exists(legacyDatabase))
                await StartLocalService(8770, legacyDatabase);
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
                    "if (location.origin === 'https://inventory.localhost') window.inventoryDevelopment = { current: 8769, previous: 8770 };");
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
            core.WebMessageReceived += (source, message) =>
            {
                Uri origin;
                if (!Uri.TryCreate(message.Source, UriKind.Absolute, out origin) ||
                    origin.Scheme != Uri.UriSchemeHttps || origin.Host != AppHost) return;
                string value;
                try { value = message.TryGetWebMessageAsString(); }
                catch (ArgumentException) { return; }
                if (!value.StartsWith("lcsc.open:", StringComparison.Ordinal) || value.Length > 220) return;
                string query = value.Substring("lcsc.open:".Length).Trim();
                string start = System.Text.RegularExpressions.Regex.IsMatch(query, "^C[0-9]{1,20}$")
                    ? "https://www.lcsc.com/product-detail/" + query + ".html"
                    : query.Length == 0 ? "https://www.szlcsc.com/" : "https://so.szlcsc.com/global.html?k=" + Uri.EscapeDataString(query);
                BeginInvoke((Action)(() =>
                {
                    if (IsDisposed) return;
                    using (var store = new MarketplaceWindow(start))
                    {
                        if (store.ShowDialog(this) == DialogResult.OK && !IsDisposed)
                            core.PostWebMessageAsString("lcsc.copy:" + store.ProductText);
                    }
                }));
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

internal sealed class MarketplaceWindow : Form
{
    private readonly WebView2 browser = new WebView2 { Dock = DockStyle.Fill };
    private readonly Label status = new Label { AutoSize = true, Padding = new Padding(6, 8, 4, 4) };
    public string ProductText { get; private set; }

    public MarketplaceWindow(string start)
    {
        Text = "立创商城 · 选料";
        ClientSize = new Size(1040, 750);
        MinimumSize = new Size(680, 490);
        StartPosition = FormStartPosition.CenterParent;
        var toolbar = new FlowLayoutPanel { Dock = DockStyle.Top, AutoSize = true, Padding = new Padding(6), WrapContents = true };
        var add = new Button { Text = "带回已复制的商品", AutoSize = true };
        add.Click += (sender, args) =>
        {
            try
            {
                string product = Clipboard.GetText().Trim();
                if (product.Length == 0 || product.Length > 2000)
                {
                    status.Text = "请先在商品页复制一份商品资料（最多 2000 字）。";
                    return;
                }
                ProductText = product;
                DialogResult = DialogResult.OK;
            }
            catch (System.Runtime.InteropServices.ExternalException)
            {
                status.Text = "剪贴板暂不可用，请稍后重试。";
            }
        };
        var external = new Button { Text = "在浏览器打开", AutoSize = true };
        external.Click += (sender, args) =>
        {
            try
            {
                Uri target = browser.Source;
                Process.Start(new ProcessStartInfo(IsMarketplace(target) ? target.AbsoluteUri : start) { UseShellExecute = true });
            }
            catch (Exception) { status.Text = "暂时无法打开默认浏览器。"; }
        };
        toolbar.Controls.Add(add);
        toolbar.Controls.Add(external);
        toolbar.Controls.Add(status);
        Controls.Add(browser);
        Controls.Add(toolbar);
        status.Text = "在商品页复制信息后，用左侧按钮带回入库。";
        Shown += async (sender, args) =>
        {
            try
            {
                string profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "ComponentInventory", "MarketplaceWebView2");
                var environment = await CoreWebView2Environment.CreateAsync(userDataFolder: profile);
                if (IsDisposed) return;
                await browser.EnsureCoreWebView2Async(environment);
                if (IsDisposed) return;
                var core = browser.CoreWebView2;
                core.Settings.IsWebMessageEnabled = false;
                core.Settings.AreHostObjectsAllowed = false;
                core.NavigationStarting += (s, e) =>
                {
                    Uri target;
                    if (!Uri.TryCreate(e.Uri, UriKind.Absolute, out target) || !IsMarketplace(target))
                    {
                        e.Cancel = true;
                        status.Text = "此页面可在系统浏览器继续。";
                    }
                };
                core.NavigationCompleted += (s, e) =>
                {
                    if (!e.IsSuccess) status.Text = "商城页面暂不可用，可试用系统浏览器。";
                };
                core.NewWindowRequested += (s, e) =>
                {
                    e.Handled = true;
                    Uri target;
                    if (e.IsUserInitiated && Uri.TryCreate(e.Uri, UriKind.Absolute, out target) && IsMarketplace(target))
                        core.Navigate(target.AbsoluteUri);
                };
                core.Navigate(start);
            }
            catch (Exception)
            {
                if (!IsDisposed) status.Text = "商城窗口暂不可用，可在系统浏览器打开。";
            }
        };
    }

    private static bool IsMarketplace(Uri target)
    {
        if (target == null || !target.IsAbsoluteUri || target.Scheme != Uri.UriSchemeHttps ||
            !String.IsNullOrEmpty(target.UserInfo) || !target.IsDefaultPort) return false;
        return target.Host == "szlcsc.com" || target.Host.EndsWith(".szlcsc.com", StringComparison.OrdinalIgnoreCase)
            || target.Host == "www.lcsc.com";
    }
}
