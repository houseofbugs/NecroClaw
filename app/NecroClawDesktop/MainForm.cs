using System.Diagnostics;
using System.Net.Http;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace NecroClawDesktop;

internal sealed class MainForm : Form
{
    private const int DwmwaUseImmersiveDarkModeBefore20H1 = 19;
    private const int DwmwaUseImmersiveDarkMode = 20;
    private const int DwmwaBorderColor = 34;
    private const int DwmwaCaptionColor = 35;

    private static readonly Color DarkObsidian = Color.FromArgb(10, 14, 16);
    private static readonly Color NeonGreen = Color.FromArgb(57, 255, 106);
    private static readonly Color MutedSage = Color.FromArgb(148, 178, 162);

    private readonly int _port;
    private readonly string _targetUrl;
    private readonly string _statusUrl;
    private readonly bool _startFullscreen;

    private readonly WebView2 _webView;
    private readonly Panel _splashPanel;
    private readonly Label _splashStatus;
    private readonly HttpClient _http;

    private ChildProcessJob? _job;
    private Process? _backendProcess;
    private bool _isFullscreen;
    private FormBorderStyle _savedBorderStyle = FormBorderStyle.Sizable;
    private FormWindowState _savedWindowState = FormWindowState.Normal;
    private Rectangle _savedBounds;
    private bool _closing;

    public MainForm(int port, string? customUrl, bool startFullscreen)
    {
        _port = port;
        _startFullscreen = startFullscreen;
        _targetUrl = string.IsNullOrWhiteSpace(customUrl)
            ? $"http://127.0.0.1:{_port}/sim3d"
            : customUrl;
        _statusUrl = DeriveStatusUrl(_targetUrl, _port);

        _http = new HttpClient { Timeout = TimeSpan.FromMilliseconds(900) };

        Text = "NecroClaw RTX 3D Digital Twin — TH3D Studio";
        BackColor = DarkObsidian;
        ForeColor = Color.FromArgb(227, 240, 232);
        KeyPreview = true;
        MinimumSize = new Size(960, 600);

        // 1600x960 default centered window (clamped gently if display working area is smaller)
        Rectangle workArea = Screen.PrimaryScreen?.WorkingArea ?? new Rectangle(0, 0, 1920, 1080);
        int winW = Math.Min(1600, Math.Max(960, workArea.Width - 24));
        int winH = Math.Min(960, Math.Max(600, workArea.Height - 24));
        Size = new Size(winW, winH);
        StartPosition = FormStartPosition.CenterScreen;

        Icon = LoadEmbeddedIcon();

        _webView = new WebView2
        {
            Dock = DockStyle.Fill,
            DefaultBackgroundColor = DarkObsidian,
            Visible = false,
        };
        Controls.Add(_webView);

        _splashPanel = new Panel
        {
            Dock = DockStyle.Fill,
            BackColor = DarkObsidian,
        };

        var splashStack = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            ColumnCount = 1,
            RowCount = 4,
            BackColor = DarkObsidian,
        };
        splashStack.RowStyles.Add(new RowStyle(SizeType.Percent, 44f));
        splashStack.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        splashStack.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        splashStack.RowStyles.Add(new RowStyle(SizeType.Percent, 56f));

        var titleLbl = new Label
        {
            Text = "NECROCLAW  //  TH3D STUDIO",
            ForeColor = NeonGreen,
            Font = new Font("Cascadia Code", 18f, FontStyle.Bold, GraphicsUnit.Point),
            AutoSize = true,
            Anchor = AnchorStyles.None,
            Padding = new Padding(0, 0, 0, 8),
        };

        _splashStatus = new Label
        {
            Text = "Initializing RTX 3D Desktop Engine…",
            ForeColor = MutedSage,
            Font = new Font("Cascadia Code", 10.5f, FontStyle.Regular, GraphicsUnit.Point),
            AutoSize = true,
            Anchor = AnchorStyles.None,
        };

        splashStack.Controls.Add(new Panel { BackColor = DarkObsidian }, 0, 0);
        splashStack.Controls.Add(titleLbl, 0, 1);
        splashStack.Controls.Add(_splashStatus, 0, 2);
        splashStack.Controls.Add(new Panel { BackColor = DarkObsidian }, 0, 3);
        _splashPanel.Controls.Add(splashStack);
        Controls.Add(_splashPanel);
        _splashPanel.BringToFront();

        Load += OnMainFormLoad;
        FormClosing += OnMainFormClosing;
    }

    private static string DeriveStatusUrl(string targetUrl, int fallbackPort)
    {
        if (Uri.TryCreate(targetUrl, UriKind.Absolute, out Uri? uri)
            && (uri.Scheme == Uri.UriSchemeHttp || uri.Scheme == Uri.UriSchemeHttps))
        {
            return $"{uri.Scheme}://{uri.Host}:{uri.Port}/api/v1/status";
        }
        return $"http://127.0.0.1:{fallbackPort}/api/v1/status";
    }

    private static Icon? LoadEmbeddedIcon()
    {
        try
        {
            Assembly asm = Assembly.GetExecutingAssembly();
            using Stream? stream = asm.GetManifestResourceStream("NecroClawDesktop.necroclaw.ico");
            if (stream is not null)
            {
                return new Icon(stream);
            }
        }
        catch
        {
            // Fall through to executable icon
        }

        try
        {
            string exePath = Application.ExecutablePath;
            if (File.Exists(exePath))
            {
                return Icon.ExtractAssociatedIcon(exePath);
            }
        }
        catch
        {
            // Ignore
        }

        return null;
    }

    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        ApplyDarkDwmTitleBar();
    }

    private void ApplyDarkDwmTitleBar()
    {
        try
        {
            int useDark = 1;
            _ = DwmSetWindowAttribute(Handle, DwmwaUseImmersiveDarkMode, ref useDark, sizeof(int));
            _ = DwmSetWindowAttribute(Handle, DwmwaUseImmersiveDarkModeBefore20H1, ref useDark, sizeof(int));

            // Win11 custom obsidian titlebar & subtle dark-green frame border (COLORREF 0x00BBGGRR)
            int captionColor = 0x00100E0A;
            int borderColor = 0x00344A34;
            _ = DwmSetWindowAttribute(Handle, DwmwaCaptionColor, ref captionColor, sizeof(int));
            _ = DwmSetWindowAttribute(Handle, DwmwaBorderColor, ref borderColor, sizeof(int));
        }
        catch
        {
            // Safe fallback on older Windows builds
        }
    }

    protected override bool ProcessCmdKey(ref Message msg, Keys keyData)
    {
        if (keyData == Keys.F11 || keyData == (Keys.Alt | Keys.Enter))
        {
            ToggleFullscreen();
            return true;
        }
        return base.ProcessCmdKey(ref msg, keyData);
    }

    private void ToggleFullscreen()
    {
        if (!_isFullscreen)
        {
            _savedBorderStyle = FormBorderStyle;
            _savedWindowState = WindowState;
            _savedBounds = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;

            Screen screen = Screen.FromControl(this);
            SuspendLayout();
            FormBorderStyle = FormBorderStyle.None;
            WindowState = FormWindowState.Normal;
            Bounds = screen.Bounds;
            ResumeLayout(true);
            _isFullscreen = true;
        }
        else
        {
            SuspendLayout();
            FormBorderStyle = _savedBorderStyle;
            WindowState = _savedWindowState;
            if (_savedWindowState == FormWindowState.Normal && _savedBounds.Width > 0 && _savedBounds.Height > 0)
            {
                Bounds = _savedBounds;
            }
            ResumeLayout(true);
            ApplyDarkDwmTitleBar();
            _isFullscreen = false;
        }

        NotifyWebFullscreenState();
    }

    private void NotifyWebFullscreenState()
    {
        try
        {
            string payload = JsonSerializer.Serialize(new { type = "fullscreenState", fullscreen = _isFullscreen });
            _webView.CoreWebView2?.PostWebMessageAsJson(payload);
        }
        catch
        {
            // Ignore if WebView2 is not ready yet
        }
    }

    private async void OnMainFormLoad(object? sender, EventArgs e)
    {
        if (_startFullscreen)
        {
            ToggleFullscreen();
        }

        try
        {
            // Initialize WebView2 environment in parallel with backend check/startup
            Task webViewInitTask = InitializeWebViewAsync();
            Task<bool> backendTask = EnsureBackendRunningAsync();

            await webViewInitTask;
            bool backendReady = await backendTask;

            if (_closing)
            {
                return;
            }

            if (!backendReady)
            {
                _splashStatus.ForeColor = Color.FromArgb(255, 86, 102);
                _splashStatus.Text = $"Could not connect to NecroClaw backend at {_statusUrl}.\nEnsure Python 3 is installed and retry.";
                return;
            }

            _splashStatus.Text = "Loading NecroClaw 3D Viewport…";
            _webView.Source = new Uri(_targetUrl);
        }
        catch (Exception ex)
        {
            if (!_closing)
            {
                _splashStatus.ForeColor = Color.FromArgb(255, 86, 102);
                _splashStatus.Text = $"Startup error: {ex.Message}";
            }
        }
    }

    private async Task InitializeWebViewAsync()
    {
        string userDataFolder = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "NecroClaw",
            "WebView2");
        Directory.CreateDirectory(userDataFolder);

        var envOptions = new CoreWebView2EnvironmentOptions
        {
            AdditionalBrowserArguments =
                "--enable-unsafe-webgpu " +
                "--ignore-gpu-blocklist " +
                "--enable-webgl2-compute-context " +
                "--disable-background-timer-throttling " +
                "--disable-renderer-backgrounding " +
                "--autoplay-policy=no-user-gesture-required",
        };

        CoreWebView2Environment env = await CoreWebView2Environment.CreateAsync(
            browserExecutableFolder: null,
            userDataFolder: userDataFolder,
            options: envOptions);

        await _webView.EnsureCoreWebView2Async(env);

        CoreWebView2 core = _webView.CoreWebView2;
        core.Settings.AreDefaultContextMenusEnabled = false;
        core.Settings.IsStatusBarEnabled = false;
        core.Settings.IsZoomControlEnabled = false;
        core.Settings.IsPinchZoomEnabled = false;
        core.Settings.AreDevToolsEnabled = true;

        core.WebMessageReceived += (_, args) =>
        {
            try
            {
                using JsonDocument doc = JsonDocument.Parse(args.WebMessageAsJson);
                if (doc.RootElement.TryGetProperty("type", out JsonElement typeEl))
                {
                    string? msgType = typeEl.GetString();
                    if (msgType == "toggleFullscreen")
                    {
                        BeginInvoke(ToggleFullscreen);
                    }
                    else if (msgType == "queryFullscreen")
                    {
                        BeginInvoke(NotifyWebFullscreenState);
                    }
                }
            }
            catch
            {
                // Ignore malformed messages
            }
        };

        core.ContainsFullScreenElementChanged += (_, _) =>
        {
            bool wantsFs = core.ContainsFullScreenElement;
            if (wantsFs != _isFullscreen)
            {
                BeginInvoke(ToggleFullscreen);
            }
        };

        core.NavigationCompleted += (_, args) =>
        {
            if (_closing) return;
            if (args.IsSuccess)
            {
                _webView.Visible = true;
                _splashPanel.Visible = false;
                _webView.Focus();
                NotifyWebFullscreenState();
            }
            else
            {
                _splashStatus.ForeColor = Color.FromArgb(255, 186, 59);
                _splashStatus.Text = $"Viewport load warning ({args.WebErrorStatus}) — retrying…";
            }
        };

        _webView.KeyDown += (_, args) =>
        {
            if (args.KeyCode == Keys.F11 || (args.Alt && args.KeyCode == Keys.Enter))
            {
                args.Handled = true;
                args.SuppressKeyPress = true;
                ToggleFullscreen();
            }
        };
    }

    private async Task<bool> IsBackendRespondingAsync()
    {
        try
        {
            using HttpResponseMessage resp = await _http.GetAsync(_statusUrl);
            return resp.IsSuccessStatusCode;
        }
        catch
        {
            return false;
        }
    }

    private async Task<bool> EnsureBackendRunningAsync()
    {
        if (await IsBackendRespondingAsync())
        {
            return true;
        }

        string? repoRoot = FindRepoRoot();
        if (repoRoot is null)
        {
            return false;
        }

        string simScript = Path.Combine(repoRoot, "software", "necroclaw_sim.py");
        _splashStatus.Text = $"Starting 120 Hz Physics Backend on :{_port}…";

        string[] pythonCandidates = { "python", "py" };
        Process? spawned = null;

        foreach (string pyExe in pythonCandidates)
        {
            try
            {
                string pyArgs = pyExe == "py"
                    ? $"-3 -B \"{simScript}\" --headless --port {_port}"
                    : $"-B \"{simScript}\" --headless --port {_port}";

                var psi = new ProcessStartInfo
                {
                    FileName = pyExe,
                    Arguments = pyArgs,
                    WorkingDirectory = repoRoot,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = false,
                    RedirectStandardError = false,
                };

                spawned = Process.Start(psi);
                if (spawned is not null)
                {
                    break;
                }
            }
            catch
            {
                spawned = null;
            }
        }

        if (spawned is null)
        {
            return false;
        }

        _backendProcess = spawned;
        _job = new ChildProcessJob();
        _job.Assign(_backendProcess);

        // Wait up to 15 seconds for the HTTP API to come online
        Stopwatch sw = Stopwatch.StartNew();
        while (sw.Elapsed < TimeSpan.FromSeconds(15) && !_closing)
        {
            if (_backendProcess.HasExited)
            {
                return await IsBackendRespondingAsync();
            }

            if (await IsBackendRespondingAsync())
            {
                return true;
            }

            await Task.Delay(150);
        }

        return await IsBackendRespondingAsync();
    }

    private static string? FindRepoRoot()
    {
        string[] starts =
        {
            AppContext.BaseDirectory,
            Environment.CurrentDirectory,
        };

        foreach (string start in starts)
        {
            DirectoryInfo? dir = new DirectoryInfo(start);
            while (dir is not null)
            {
                string candidate = Path.Combine(dir.FullName, "software", "necroclaw_sim.py");
                if (File.Exists(candidate))
                {
                    return dir.FullName;
                }
                dir = dir.Parent;
            }
        }

        return null;
    }

    private void OnMainFormClosing(object? sender, FormClosingEventArgs e)
    {
        _closing = true;
        try
        {
            _http.Dispose();
        }
        catch
        {
            // Ignore
        }

        try
        {
            if (_backendProcess is not null && !_backendProcess.HasExited)
            {
                _backendProcess.Kill(entireProcessTree: true);
                _backendProcess.WaitForExit(1000);
            }
        }
        catch
        {
            // Job object disposal below guarantees termination
        }
        finally
        {
            _backendProcess?.Dispose();
            _backendProcess = null;
            _job?.Dispose();
            _job = null;
        }
    }

    [DllImport("dwmapi.dll", PreserveSig = true)]
    private static extern int DwmSetWindowAttribute(
        nint hwnd,
        int attr,
        ref int attrValue,
        int attrSize);
}
