using System;
using System.Collections.Generic;
using System.Drawing;
using System.Diagnostics;
using System.IO;
using System.Net.Sockets;
using System.Runtime.InteropServices;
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
    internal const string AppHost = "inventory.localhost";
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
            await StartLocalService(development ? 8771 : 8766);
            if (development && File.Exists(legacyDatabase))
                await StartLocalService(8772, legacyDatabase);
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
                    "if (location.origin === 'https://inventory.localhost') window.inventoryDevelopment = { current: 8771, previous: 8772 };");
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
                if (String.IsNullOrEmpty(value) || !value.StartsWith("lcsc.open:", StringComparison.Ordinal) || value.Length > 1200) return;
                string[] command = value.Split(new[] { ':' }, 5);
                int capacity;
                Guid draft;
                if (command.Length != 5 || !Int32.TryParse(command[1], out capacity) || capacity < 0 || capacity > 250 ||
                    String.IsNullOrWhiteSpace(command[2]) || !Guid.TryParse(command[3], out draft)) return;
                string scope = Uri.UnescapeDataString(command[2]);
                string query = command[4].Trim();
                string start = System.Text.RegularExpressions.Regex.IsMatch(query, "^C[0-9]{1,20}$")
                    ? "https://www.lcsc.com/product-detail/" + query + ".html"
                    : query.Length == 0 ? "https://www.szlcsc.com/" : "https://so.szlcsc.com/global.html?k=" + Uri.EscapeDataString(query);
                BeginInvoke((Action)(() =>
                {
                    if (IsDisposed) return;
                    using (var store = new MarketplaceWindow(start, capacity, scope, draft, environment))
                    {
                        if (store.ShowDialog(this) == DialogResult.OK && !IsDisposed)
                            core.PostWebMessageAsString("lcsc.batch:" + store.ProductsJson);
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
    private const int ClipboardUpdate = 0x031D;
    private const string QueueSubmit = "lcsc.queue.submit:";

    [DllImport("user32.dll")]
    private static extern bool AddClipboardFormatListener(IntPtr window);
    [DllImport("user32.dll")]
    private static extern bool RemoveClipboardFormatListener(IntPtr window);
    [DllImport("user32.dll")]
    private static extern uint GetClipboardSequenceNumber();
    [DllImport("user32.dll")]
    private static extern IntPtr GetForegroundWindow();

    private readonly WebView2 browser = new WebView2 { Dock = DockStyle.Fill };
    private readonly WebView2 queue = new WebView2 { Dock = DockStyle.Fill, Margin = new Padding(0) };
    private readonly Label status = new Label { AutoSize = true, Padding = new Padding(6, 8, 4, 4) };
    private readonly Queue<string> waitingCopies = new Queue<string>();
    private bool listening;
    private bool queueReady;
    private bool unsaved;
    private uint clipboardSequence;
    public string ProductsJson { get; private set; }

    public MarketplaceWindow(string start, int capacity, string scope, Guid draft, CoreWebView2Environment appEnvironment)
    {
        Text = "立创商城 · 选料";
        ClientSize = new Size(1250, 760);
        MinimumSize = new Size(720, 490);
        StartPosition = FormStartPosition.CenterParent;
        var toolbar = new FlowLayoutPanel { Dock = DockStyle.Top, AutoSize = true, Padding = new Padding(6), WrapContents = true };
        var add = new Button { Text = "补录剪贴板", AutoSize = true };
        add.Click += async (sender, args) => await CaptureClipboard(GetClipboardSequenceNumber(), true);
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
        var layout = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1 };
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 360));
        layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        layout.Controls.Add(browser, 0, 0);
        layout.Controls.Add(queue, 1, 0);
        Controls.Add(layout);
        Controls.Add(toolbar);
        status.Text = "复制详情后自动加入右侧列表。";
        Shown += async (sender, args) =>
        {
            clipboardSequence = GetClipboardSequenceNumber();
            listening = AddClipboardFormatListener(Handle);
            if (!listening) status.Text = "自动记录暂不可用，可以点「补录剪贴板」。";
            await InitializeQueue(capacity, scope, draft, appEnvironment);
        };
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

    protected override void WndProc(ref Message message)
    {
        if (message.Msg == ClipboardUpdate && listening && GetForegroundWindow() == Handle)
        {
            uint sequence = GetClipboardSequenceNumber();
            if (sequence != clipboardSequence)
            {
                clipboardSequence = sequence;
                var capture = CaptureClipboard(sequence, false);
            }
        }
        base.WndProc(ref message);
    }

    protected override void OnHandleDestroyed(EventArgs args)
    {
        if (listening) RemoveClipboardFormatListener(Handle);
        listening = false;
        base.OnHandleDestroyed(args);
    }

    protected override void OnFormClosing(FormClosingEventArgs args)
    {
        if (unsaved && ProductsJson == null && args.CloseReason == CloseReason.UserClosing)
        {
            args.Cancel = MessageBox.Show(this, "列表的最新改动未能写入本机。确定关闭商城窗口吗？",
                Text, MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) != DialogResult.Yes;
        }
        base.OnFormClosing(args);
    }

    private async Task CaptureClipboard(uint sequence, bool manual)
    {
        for (int attempt = 0; attempt < 4; attempt++)
        {
            if (IsDisposed || !IsHandleCreated || GetClipboardSequenceNumber() != sequence ||
                (!manual && GetForegroundWindow() != Handle)) return;
            string product = null;
            try { product = Clipboard.GetText(TextDataFormat.UnicodeText).Trim(); }
            catch (ExternalException) { }
            if (product == null)
            {
                await Task.Delay(60);
                continue;
            }
            if (product.Length == 0 || product.Length > 2000)
            {
                if (manual) status.Text = "请先复制一份商品的详情文字。";
                return;
            }
            string message = (manual ? "lcsc.paste:" : "lcsc.copy:") + product;
            if (queueReady) queue.CoreWebView2.PostWebMessageAsString(message);
            else if (waitingCopies.Count < 250) waitingCopies.Enqueue(message);
            return;
        }
        if (manual && !IsDisposed) status.Text = "剪贴板暂不可用，请重试。";
    }

    private async Task InitializeQueue(int capacity, string scope, Guid draft, CoreWebView2Environment environment)
    {
        try
        {
            await queue.EnsureCoreWebView2Async(environment);
            if (IsDisposed) return;
            var core = queue.CoreWebView2;
            string address = "https://" + InventoryWindow.AppHost + "/index.html?lcsc-queue=" + capacity
                + "&scope=" + Uri.EscapeDataString(scope) + "&draft=" + draft.ToString();
            core.SetVirtualHostNameToFolderMapping(InventoryWindow.AppHost,
                Path.Combine(AppContext.BaseDirectory, "wwwroot"), CoreWebView2HostResourceAccessKind.Deny);
            core.Settings.AreHostObjectsAllowed = false;
            core.NavigationStarting += (s, e) => e.Cancel = e.Uri != address;
            core.NewWindowRequested += (s, e) => e.Handled = true;
            core.WebMessageReceived += (s, message) =>
            {
                if (message.Source != address) return;
                string value;
                try { value = message.TryGetWebMessageAsString(); }
                catch (ArgumentException) { return; }
                if (value == "lcsc.queue.ready")
                {
                    queueReady = true;
                    while (waitingCopies.Count > 0) core.PostWebMessageAsString(waitingCopies.Dequeue());
                }
                else if (value == "lcsc.queue.dirty") unsaved = true;
                else if (value == "lcsc.queue.saved") unsaved = false;
                else if (!String.IsNullOrEmpty(value) && value.Length < 4000000 &&
                    value.StartsWith(QueueSubmit, StringComparison.Ordinal))
                {
                    ProductsJson = value.Substring(QueueSubmit.Length);
                    BeginInvoke((Action)(() => DialogResult = DialogResult.OK));
                }
            };
            core.Navigate(address);
        }
        catch (Exception)
        {
            if (!IsDisposed) status.Text = "待入库列表暂未打开，请关闭商城窗口后重试。";
        }
    }

    private static bool IsMarketplace(Uri target)
    {
        if (target == null || !target.IsAbsoluteUri || target.Scheme != Uri.UriSchemeHttps ||
            !String.IsNullOrEmpty(target.UserInfo) || !target.IsDefaultPort) return false;
        return target.Host == "szlcsc.com" || target.Host.EndsWith(".szlcsc.com", StringComparison.OrdinalIgnoreCase)
            || target.Host == "www.lcsc.com";
    }
}
