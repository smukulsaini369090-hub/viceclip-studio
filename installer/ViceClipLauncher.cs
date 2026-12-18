using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

namespace ViceClipLauncher
{
    public class LauncherForm : Form
    {
        private string _rootDir;
        private bool _singlePortMode;
        private string _studioUrl;
        private readonly bool _needsOnboarding;

        private readonly Label _titleLabel;
        private readonly Label _subLabel;
        private readonly Label _statusLabel;

        // Runtime controls
        private readonly Panel _runtimePanel;
        private readonly ProgressBar _progressBar;
        private readonly TextBox _logBox;
        private readonly Button _openBtn;
        private readonly Button _outputsBtn;
        private readonly Button _repairBtn;
        private readonly Button _exitBtn;

        // First-run permission & configuration controls
        private readonly Panel _consentPanel;
        private readonly TextBox _dirBox;
        private readonly Button _browseBtn;
        private readonly CheckBox _depsConsentChk;
        private readonly CheckBox _shortcutChk;
        private readonly TextBox _geminiKeyBox;
        private readonly ComboBox _cookiesCombo;
        private readonly Button _allowStartBtn;
        private readonly Button _cancelBtn;

        private Process _backendProc;
        private Process _frontendProc;
        private ChildProcessJob _childJob;
        private volatile bool _shuttingDown = false;
        private volatile bool _browserOpened = false;
        private volatile bool _workflowActive = false;
        private int _repairBusy = 0;

        private static readonly Regex SecretRedactor = new Regex(
            @"(AIza[0-9A-Za-z_\-]{20,}|AQ\.[0-9A-Za-z_\-\.]{20,}|(?i)(authorization\s*[:=]\s*bearer\s+|x-worker-token\s*[:=]\s*|[?&](?:token|key|api_key)=)[^\s,&;""']+)",
            RegexOptions.Compiled
        );

        private static readonly Color BgDark = Color.FromArgb(9, 9, 11);
        private static readonly Color CardBg = Color.FromArgb(24, 24, 27);
        private static readonly Color BorderCol = Color.FromArgb(63, 63, 70);
        private static readonly Color Amber = Color.FromArgb(245, 158, 11);
        private static readonly Color Emerald = Color.FromArgb(16, 185, 129);
        private static readonly Color TextMain = Color.FromArgb(250, 250, 250);
        private static readonly Color TextMuted = Color.FromArgb(161, 161, 170);

        public LauncherForm(string exeDir, string resolvedRoot)
        {
            bool hasExistingRoot = Program.IsValidAppRoot(resolvedRoot);
            string defaultNewDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "ViceClip-Studio"
            );
            _rootDir = hasExistingRoot ? resolvedRoot : defaultNewDir;
            RefreshUrlMode();

            bool hasVenv = hasExistingRoot && File.Exists(Path.Combine(_rootDir, ".venv", "Scripts", "python.exe"));
            _needsOnboarding = !hasExistingRoot || !hasVenv;

            this.Text = "ViceClip Studio";
            this.Size = _needsOnboarding ? new Size(640, 480) : new Size(600, 420);
            this.MinimumSize = new Size(580, 400);
            this.StartPosition = FormStartPosition.CenterScreen;
            this.BackColor = BgDark;
            this.ForeColor = TextMain;
            this.Font = new Font("Segoe UI", 9.5f);

            try { this.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

            _titleLabel = new Label();
            _titleLabel.Text = "VICECLIP STUDIO  ·  AI SHORTS WORKSTATION";
            _titleLabel.Font = new Font("Segoe UI Semibold", 11.5f);
            _titleLabel.ForeColor = Amber;
            _titleLabel.Location = new Point(20, 16);
            _titleLabel.AutoSize = true;
            this.Controls.Add(_titleLabel);

            _statusLabel = new Label();
            _statusLabel.Text = _needsOnboarding
                ? "Permission needed — review setup options below before anything is installed."
                : "Starting local GPU studio...";
            _statusLabel.Font = new Font("Segoe UI Semibold", 9.5f);
            _statusLabel.ForeColor = _needsOnboarding ? Amber : TextMain;
            _statusLabel.Location = new Point(20, 44);
            _statusLabel.Size = new Size(580, 22);
            _statusLabel.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
            this.Controls.Add(_statusLabel);

            _subLabel = new Label();
            _subLabel.Text = _needsOnboarding
                ? (hasExistingRoot ? "Detected existing folder: " + _rootDir : "Install target: " + _rootDir + " (zero admin required)")
                : ("Studio URL: " + _studioUrl + "  ·  Folder: " + _rootDir);
            _subLabel.Font = new Font("Segoe UI", 8.5f);
            _subLabel.ForeColor = TextMuted;
            _subLabel.Location = new Point(20, 68);
            _subLabel.Size = new Size(580, 20);
            _subLabel.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
            this.Controls.Add(_subLabel);

            // ── Consent / First-Run Onboarding Panel ──
            _consentPanel = new Panel();
            _consentPanel.Location = new Point(20, 96);
            _consentPanel.Size = new Size(584, 326);
            _consentPanel.Anchor = AnchorStyles.Top | AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right;
            _consentPanel.BackColor = CardBg;
            _consentPanel.BorderStyle = BorderStyle.FixedSingle;
            _consentPanel.Visible = _needsOnboarding;
            this.Controls.Add(_consentPanel);

            int cy = 14;
            Label dirLbl = new Label();
            dirLbl.Text = hasExistingRoot ? "Studio Folder (existing app detected):" : "Install Location (no admin password needed):";
            dirLbl.Font = new Font("Segoe UI Semibold", 8.5f);
            dirLbl.ForeColor = TextMuted;
            dirLbl.Location = new Point(16, cy);
            dirLbl.AutoSize = true;
            _consentPanel.Controls.Add(dirLbl);

            cy += 20;
            _dirBox = new TextBox();
            _dirBox.Text = _rootDir;
            _dirBox.BackColor = BgDark;
            _dirBox.ForeColor = TextMain;
            _dirBox.BorderStyle = BorderStyle.FixedSingle;
            _dirBox.Font = new Font("Consolas", 8.5f);
            _dirBox.Location = new Point(16, cy);
            _dirBox.Size = new Size(444, 24);
            _dirBox.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
            _consentPanel.Controls.Add(_dirBox);

            _browseBtn = new Button();
            _browseBtn.Text = "Change...";
            _browseBtn.Location = new Point(468, cy - 1);
            _browseBtn.Size = new Size(96, 25);
            _browseBtn.FlatStyle = FlatStyle.Flat;
            _browseBtn.FlatAppearance.BorderColor = BorderCol;
            _browseBtn.BackColor = BgDark;
            _browseBtn.ForeColor = TextMain;
            _browseBtn.Cursor = Cursors.Hand;
            _browseBtn.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            _browseBtn.Click += delegate { BrowseFolder(); };
            _consentPanel.Controls.Add(_browseBtn);

            cy += 34;
            _depsConsentChk = new CheckBox();
            _depsConsentChk.Text = "Allow installing missing Python 3.12, FFmpeg, Deno & PyTorch AI runtime (.venv)";
            _depsConsentChk.Checked = true;
            _depsConsentChk.ForeColor = TextMain;
            _depsConsentChk.Font = new Font("Segoe UI", 9f);
            _depsConsentChk.Location = new Point(16, cy);
            _depsConsentChk.AutoSize = true;
            _consentPanel.Controls.Add(_depsConsentChk);

            cy += 26;
            _shortcutChk = new CheckBox();
            _shortcutChk.Text = "Create Desktop & Start Menu shortcuts (with Windows Apps uninstall entry)";
            _shortcutChk.Checked = true;
            _shortcutChk.ForeColor = TextMain;
            _shortcutChk.Font = new Font("Segoe UI", 9f);
            _shortcutChk.Location = new Point(16, cy);
            _shortcutChk.AutoSize = true;
            _consentPanel.Controls.Add(_shortcutChk);

            cy += 34;
            Label optHdr = new Label();
            optHdr.Text = "Optional First-Run Settings (100% skipable — free local AI & Manual mode work without keys):";
            optHdr.Font = new Font("Segoe UI Semibold", 8.5f);
            optHdr.ForeColor = Amber;
            optHdr.Location = new Point(16, cy);
            optHdr.AutoSize = true;
            _consentPanel.Controls.Add(optHdr);

            cy += 22;
            Label gemLbl = new Label();
            gemLbl.Text = "Gemini API Key (optional):";
            gemLbl.ForeColor = TextMuted;
            gemLbl.Font = new Font("Segoe UI", 8.5f);
            gemLbl.Location = new Point(16, cy + 3);
            gemLbl.Size = new Size(168, 20);
            _consentPanel.Controls.Add(gemLbl);

            _geminiKeyBox = new TextBox();
            _geminiKeyBox.UseSystemPasswordChar = true;
            _geminiKeyBox.BackColor = BgDark;
            _geminiKeyBox.ForeColor = TextMain;
            _geminiKeyBox.BorderStyle = BorderStyle.FixedSingle;
            _geminiKeyBox.Font = new Font("Consolas", 8.5f);
            _geminiKeyBox.Location = new Point(190, cy);
            _geminiKeyBox.Size = new Size(374, 24);
            _geminiKeyBox.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
            _consentPanel.Controls.Add(_geminiKeyBox);

            cy += 32;
            Label ckLbl = new Label();
            ckLbl.Text = "YouTube Cookies Browser:";
            ckLbl.ForeColor = TextMuted;
            ckLbl.Font = new Font("Segoe UI", 8.5f);
            ckLbl.Location = new Point(16, cy + 3);
            ckLbl.Size = new Size(168, 20);
            _consentPanel.Controls.Add(ckLbl);

            _cookiesCombo = new ComboBox();
            _cookiesCombo.DropDownStyle = ComboBoxStyle.DropDownList;
            _cookiesCombo.BackColor = BgDark;
            _cookiesCombo.ForeColor = TextMain;
            _cookiesCombo.FlatStyle = FlatStyle.Flat;
            _cookiesCombo.Font = new Font("Segoe UI", 8.5f);
            _cookiesCombo.Location = new Point(190, cy);
            _cookiesCombo.Size = new Size(210, 24);
            _cookiesCombo.Items.AddRange(new object[] { "None (Skip / Set later in UI)", "firefox", "chrome", "edge", "brave" });
            _cookiesCombo.SelectedIndex = 0;
            _consentPanel.Controls.Add(_cookiesCombo);

            Label noteLbl = new Label();
            noteLbl.Text = "Keys stay local in .env and are never logged.";
            noteLbl.ForeColor = TextMuted;
            noteLbl.Font = new Font("Segoe UI", 8f);
            noteLbl.Location = new Point(16, cy + 36);
            noteLbl.AutoSize = true;
            _consentPanel.Controls.Add(noteLbl);

            _allowStartBtn = CreateButton("Allow && Start Setup", 16, 268, 200, true);
            _allowStartBtn.Anchor = AnchorStyles.Bottom | AnchorStyles.Left;
            _allowStartBtn.Click += delegate { BeginApprovedSetup(); };
            _consentPanel.Controls.Add(_allowStartBtn);

            _cancelBtn = CreateButton("Cancel", 464, 268, 100, false);
            _cancelBtn.Anchor = AnchorStyles.Bottom | AnchorStyles.Right;
            _cancelBtn.Click += delegate { this.Close(); };
            _consentPanel.Controls.Add(_cancelBtn);

            // ── Runtime / Live Console Panel ──
            _runtimePanel = new Panel();
            _runtimePanel.Location = new Point(20, 96);
            _runtimePanel.Size = new Size(544, 272);
            _runtimePanel.Anchor = AnchorStyles.Top | AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right;
            _runtimePanel.Visible = !_needsOnboarding;
            this.Controls.Add(_runtimePanel);

            _progressBar = new ProgressBar();
            _progressBar.Minimum = 0;
            _progressBar.Maximum = 100;
            _progressBar.Value = _needsOnboarding ? 0 : 100;
            _progressBar.Location = new Point(0, 0);
            _progressBar.Size = new Size(544, 10);
            _progressBar.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
            _progressBar.Visible = _needsOnboarding;
            _runtimePanel.Controls.Add(_progressBar);

            _logBox = new TextBox();
            _logBox.Multiline = true;
            _logBox.ReadOnly = true;
            _logBox.ScrollBars = ScrollBars.Vertical;
            _logBox.BackColor = CardBg;
            _logBox.ForeColor = TextMain;
            _logBox.BorderStyle = BorderStyle.FixedSingle;
            _logBox.Font = new Font("Consolas", 8.5f);
            _logBox.Location = new Point(0, 14);
            _logBox.Size = new Size(544, 208);
            _logBox.Anchor = AnchorStyles.Top | AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right;
            _runtimePanel.Controls.Add(_logBox);

            int btnY = 232;
            _openBtn = CreateButton("Open Studio", 0, btnY, 130, true);
            _openBtn.Enabled = false;
            _openBtn.BackColor = CardBg;
            _openBtn.ForeColor = TextMuted;
            _openBtn.FlatAppearance.BorderColor = BorderCol;
            _openBtn.Cursor = Cursors.Default;
            _openBtn.Click += delegate
            {
                if (_openBtn.Enabled) OpenBrowser(_studioUrl);
            };
            _openBtn.Anchor = AnchorStyles.Bottom | AnchorStyles.Left;
            _runtimePanel.Controls.Add(_openBtn);

            _outputsBtn = CreateButton("Saved Shorts", 138, btnY, 122, false);
            _outputsBtn.Click += delegate { OpenOutputsFolder(); };
            _outputsBtn.Anchor = AnchorStyles.Bottom | AnchorStyles.Left;
            _runtimePanel.Controls.Add(_outputsBtn);

            _repairBtn = CreateButton("Repair Setup", 268, btnY, 118, false);
            _repairBtn.Click += delegate { RunRepairSetupAsync(); };
            _repairBtn.Anchor = AnchorStyles.Bottom | AnchorStyles.Left;
            _runtimePanel.Controls.Add(_repairBtn);

            _exitBtn = CreateButton("Quit App", 442, btnY, 102, false);
            _exitBtn.Click += delegate { this.Close(); };
            _exitBtn.Anchor = AnchorStyles.Bottom | AnchorStyles.Right;
            _runtimePanel.Controls.Add(_exitBtn);

            this.FormClosing += delegate
            {
                _shuttingDown = true;
                StopAllEngines();
            };

            if (!_needsOnboarding)
            {
                this.Shown += delegate
                {
                    if (_workflowActive) return;
                    _workflowActive = true;
                    Thread worker = new Thread(StartWorkflow);
                    worker.IsBackground = true;
                    worker.Start();
                };
            }
        }

        private void RefreshUrlMode()
        {
            _singlePortMode =
                File.Exists(Path.Combine(_rootDir, "backend", "webui", "index.html")) ||
                File.Exists(Path.Combine(_rootDir, "frontend", "out", "index.html"));
            _studioUrl = _singlePortMode ? "http://127.0.0.1:8000" : "http://localhost:3000";
        }

        private Button CreateButton(string text, int x, int y, int w, bool primary)
        {
            Button b = new Button();
            b.Text = text;
            b.Location = new Point(x, y);
            b.Size = new Size(w, 36);
            b.FlatStyle = FlatStyle.Flat;
            b.FlatAppearance.BorderColor = primary ? Amber : BorderCol;
            b.BackColor = primary ? Amber : CardBg;
            b.ForeColor = primary ? BgDark : TextMain;
            b.Font = new Font("Segoe UI Semibold", 9f);
            b.Cursor = Cursors.Hand;
            return b;
        }

        private void BrowseFolder()
        {
            using (FolderBrowserDialog dlg = new FolderBrowserDialog())
            {
                dlg.Description = "Choose ViceClip Studio app folder";
                dlg.SelectedPath = _dirBox.Text;
                if (dlg.ShowDialog() == DialogResult.OK && !string.IsNullOrEmpty(dlg.SelectedPath))
                {
                    _dirBox.Text = dlg.SelectedPath;
                }
            }
        }

        private static string RedactSecrets(string msg)
        {
            if (string.IsNullOrEmpty(msg)) return "";
            return SecretRedactor.Replace(msg, "[REDACTED]");
        }

        private void LogLine(string msg)
        {
            if (_shuttingDown || this.IsDisposed) return;
            string safe = RedactSecrets(msg);
            try
            {
                this.BeginInvoke((MethodInvoker)delegate
                {
                    if (_logBox.IsDisposed) return;
                    if (_logBox.Lines.Length > 400)
                    {
                        _logBox.Text = string.Join(Environment.NewLine, _logBox.Lines, _logBox.Lines.Length - 200, 200) + Environment.NewLine;
                    }
                    _logBox.AppendText(safe + Environment.NewLine);
                });
            }
            catch { }
        }

        private void SetStatus(string msg, Color color)
        {
            if (_shuttingDown || this.IsDisposed) return;
            try
            {
                this.BeginInvoke((MethodInvoker)delegate
                {
                    if (_statusLabel.IsDisposed) return;
                    _statusLabel.Text = msg;
                    _statusLabel.ForeColor = color;
                });
            }
            catch { }
        }

        private void SetSubtitle(string msg)
        {
            if (_shuttingDown || this.IsDisposed) return;
            try
            {
                this.BeginInvoke((MethodInvoker)delegate
                {
                    if (_subLabel.IsDisposed) return;
                    _subLabel.Text = msg;
                });
            }
            catch { }
        }

        private void SetProgress(int pct)
        {
            if (_shuttingDown || this.IsDisposed) return;
            try
            {
                this.BeginInvoke((MethodInvoker)delegate
                {
                    if (_progressBar.IsDisposed) return;
                    _progressBar.Visible = true;
                    _progressBar.Value = Math.Max(0, Math.Min(100, pct));
                });
            }
            catch { }
        }

        private void SetOpenReady(bool ready)
        {
            if (_shuttingDown || this.IsDisposed) return;
            try
            {
                this.BeginInvoke((MethodInvoker)delegate
                {
                    if (_openBtn.IsDisposed) return;
                    _openBtn.Enabled = ready;
                    _openBtn.BackColor = ready ? Amber : CardBg;
                    _openBtn.ForeColor = ready ? BgDark : TextMuted;
                    _openBtn.FlatAppearance.BorderColor = ready ? Amber : BorderCol;
                    _openBtn.Cursor = ready ? Cursors.Hand : Cursors.Default;
                });
            }
            catch { }
        }

        private void BeginApprovedSetup()
        {
            if (_workflowActive) return;

            if (!_depsConsentChk.Checked)
            {
                MessageBox.Show(
                    "Please allow runtime setup so ViceClip Studio can check or configure Python, FFmpeg, and PyTorch.",
                    "Permission Required",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information
                );
                return;
            }

            string targetDir = (_dirBox.Text ?? "").Trim();
            if (!InstallerCore.IsValidInstallDirectory(targetDir))
            {
                MessageBox.Show(
                    "Please choose a dedicated ViceClip Studio subfolder (avoid drive roots, system folders, or special shell characters).",
                    "ViceClip Studio Setup",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Warning
                );
                return;
            }

            _rootDir = Path.GetFullPath(targetDir);
            RefreshUrlMode();

            bool createShortcuts = _shortcutChk.Checked;
            string geminiKey = (_geminiKeyBox.Text ?? "").Replace("\r", "").Replace("\n", "").Trim();
            string selectedCookie = _cookiesCombo.SelectedIndex > 0 ? (_cookiesCombo.SelectedItem as string ?? "") : "";

            _consentPanel.Visible = false;
            _runtimePanel.Visible = true;
            this.Size = new Size(600, 420);
            _logBox.Clear();
            SetOpenReady(false);
            _workflowActive = true;

            Thread worker = new Thread((ThreadStart)delegate
            {
                RunConsentInstallAndLaunch(createShortcuts, geminiKey, selectedCookie);
            });
            worker.IsBackground = true;
            worker.Start();
        }

        private void RunConsentInstallAndLaunch(bool createShortcuts, string geminiKey, string cookiesBrowser)
        {
            try
            {
                if (!Program.IsValidAppRoot(_rootDir))
                {
                    SetStatus("Step 1/4 · Unpacking ViceClip Studio files...", Amber);
                    SetSubtitle("Installing to: " + _rootDir);
                    SetProgress(10);
                    LogLine("[INSTALL] Extracting app files to: " + _rootDir);
                    InstallerCore.ExtractEmbeddedPayload(_rootDir, delegate(string m) { LogLine(m); });
                    RefreshUrlMode();
                }
                else
                {
                    LogLine("[OK] Using existing ViceClip Studio files in: " + _rootDir);
                    InstallerCore.EnsureSelfInstalled(_rootDir, delegate(string m) { LogLine(m); });
                    RefreshUrlMode();
                }

                SetSubtitle("Studio URL: " + _studioUrl + "  ·  Folder: " + _rootDir);

                if (!string.IsNullOrEmpty(geminiKey) || !string.IsNullOrEmpty(cookiesBrowser))
                {
                    InstallerCore.SaveOptionalEnvConfig(_rootDir, geminiKey, cookiesBrowser);
                    LogLine("[OK] Saved optional local preferences to .env.");
                }

                if (createShortcuts)
                {
                    SetProgress(18);
                    InstallerCore.RegisterUninstall(_rootDir);
                    InstallerCore.CreateShortcuts(_rootDir);
                    LogLine("[OK] Added Desktop & Start Menu shortcuts.");
                }

                StartWorkflow();
            }
            catch (Exception ex)
            {
                SetStatus("Setup failed: " + ex.Message, Color.IndianRed);
                LogLine("[ERROR] " + ex.ToString());
                _workflowActive = false;
            }
        }

        private string BuildRuntimePath()
        {
            List<string> extra = new List<string>();
            string localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            string wingetPkgs = Path.Combine(localApp, "Microsoft", "WinGet", "Packages");
            if (Directory.Exists(wingetPkgs))
            {
                try
                {
                    string[] ffDirs = Directory.GetDirectories(wingetPkgs, "Gyan.FFmpeg*");
                    foreach (string d in ffDirs)
                    {
                        string[] subs = Directory.GetDirectories(d, "ffmpeg-*");
                        foreach (string s in subs)
                        {
                            string bin = Path.Combine(s, "bin");
                            if (File.Exists(Path.Combine(bin, "ffmpeg.exe"))) extra.Add(bin);
                        }
                    }
                    string[] denoDirs = Directory.GetDirectories(wingetPkgs, "DenoLand.Deno*");
                    foreach (string d in denoDirs)
                    {
                        if (File.Exists(Path.Combine(d, "deno.exe"))) extra.Add(d);
                    }
                    string[] aria2Dirs = Directory.GetDirectories(wingetPkgs, "aria2.aria2*");
                    foreach (string d in aria2Dirs)
                    {
                        if (File.Exists(Path.Combine(d, "aria2c.exe")))
                        {
                            extra.Add(d);
                        }
                        else
                        {
                            string[] subs = Directory.GetDirectories(d, "aria2-*");
                            foreach (string s in subs)
                            {
                                if (File.Exists(Path.Combine(s, "aria2c.exe"))) extra.Add(s);
                            }
                        }
                    }
                }
                catch { }
            }
            string denoProfile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".deno", "bin");
            if (Directory.Exists(denoProfile)) extra.Add(denoProfile);
            string nodeDefault = @"C:\Program Files\nodejs";
            if (Directory.Exists(nodeDefault)) extra.Add(nodeDefault);
            string venvScripts = Path.Combine(_rootDir, ".venv", "Scripts");
            if (Directory.Exists(venvScripts)) extra.Add(venvScripts);

            string existing = Environment.GetEnvironmentVariable("PATH") ?? "";
            string machinePath = Environment.GetEnvironmentVariable("PATH", EnvironmentVariableTarget.Machine) ?? "";
            string userPath = Environment.GetEnvironmentVariable("PATH", EnvironmentVariableTarget.User) ?? "";
            return string.Join(";", extra.ToArray()) + ";" + userPath + ";" + machinePath + ";" + existing;
        }

        private void StartWorkflow()
        {
            try
            {
                SetOpenReady(false);
                if (!Program.IsValidAppRoot(_rootDir))
                {
                    SetStatus("App files missing — click Repair or restart Setup.", Color.IndianRed);
                    LogLine("[FAIL] App files were not found at: " + _rootDir);
                    return;
                }

                RefreshUrlMode();
                SetSubtitle("Studio URL: " + _studioUrl + "  ·  Folder: " + _rootDir);
                LogLine("[INFO] Studio root: " + _rootDir);

                if (IsEndpointAlive("127.0.0.1", 8000, "/api/health") && (_singlePortMode || IsEndpointAlive("localhost", 3000, "/")))
                {
                    SetProgress(100);
                    LogLine("[OK] ViceClip Studio is already running.");
                    SetStatus("Running cleanly at " + _studioUrl, Emerald);
                    SetOpenReady(true);
                    OpenBrowser(_studioUrl);
                    return;
                }
                if (IsTcpPortListening("127.0.0.1", 8000) && !IsEndpointAlive("127.0.0.1", 8000, "/api/health"))
                {
                    SetStatus("Port 8000 is occupied by another app. Close it and click Repair/Restart.", Color.IndianRed);
                    LogLine("[ERROR] Port 8000 is already in use by a non-ViceClip process.");
                    return;
                }

                string venvPy = Path.Combine(_rootDir, ".venv", "Scripts", "python.exe");
                if (!File.Exists(venvPy))
                {
                    SetStatus("Installing Python, FFmpeg & AI runtime...", Amber);
                    SetProgress(24);
                    LogLine("[INFO] .venv not found. Running first-time setup.ps1...");
                    int setupCode = RunPowerShellSetup();
                    if (setupCode != 0)
                    {
                        SetStatus("Setup failed (exit " + setupCode + "). Review log and click Repair Setup.", Color.IndianRed);
                        return;
                    }
                    RefreshUrlMode();
                    SetProgress(90);
                }

                if (_shuttingDown) return;

                string runtimePath = BuildRuntimePath();
                SetStatus(_singlePortMode ? "Starting GPU AI engine + Studio UI..." : "Starting GPU AI engine...", Amber);
                LogLine("[START] Booting FastAPI + NVENC backend on http://127.0.0.1:8000");

                _backendProc = StartManagedProcess(
                    venvPy,
                    "-m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000",
                    _rootDir,
                    runtimePath,
                    "[API] "
                );

                if (!_singlePortMode)
                {
                    LogLine("[START] Dev fallback: booting Next.js frontend on http://localhost:3000");
                    _frontendProc = StartManagedProcess(
                        "cmd.exe",
                        "/c npm --prefix frontend run dev",
                        _rootDir,
                        runtimePath,
                        "[WEB] "
                    );
                }

                bool backendReady = false;
                for (int i = 0; i < 60 && !_shuttingDown; i++)
                {
                    if (_backendProc == null || _backendProc.HasExited)
                    {
                        SetStatus("Backend stopped unexpectedly. Check log below.", Color.IndianRed);
                        return;
                    }
                    if (IsEndpointAlive("127.0.0.1", 8000, "/api/health"))
                    {
                        if (_singlePortMode || IsEndpointAlive("localhost", 3000, "/"))
                        {
                            backendReady = true;
                            break;
                        }
                    }
                    Thread.Sleep(500);
                }

                if (_shuttingDown) return;

                if (backendReady)
                {
                    SetProgress(100);
                    SetOpenReady(true);
                    SetStatus("LIVE · Close this window anytime to stop the app", Emerald);
                    LogLine("[READY] ViceClip Studio is ready! Opening " + _studioUrl + " ...");
                    if (!_browserOpened)
                    {
                        _browserOpened = true;
                        OpenBrowser(_studioUrl);
                    }
                }
                else
                {
                    SetStatus("Startup took too long — review logs below.", Color.IndianRed);
                }
            }
            catch (Exception ex)
            {
                SetStatus("Launch error: " + ex.Message, Color.IndianRed);
                LogLine("[ERROR] " + ex.ToString());
            }
        }

        private void RunRepairSetupAsync()
        {
            if (Interlocked.CompareExchange(ref _repairBusy, 1, 0) != 0)
            {
                return;
            }
            if (!Program.IsValidAppRoot(_rootDir))
            {
                Interlocked.Exchange(ref _repairBusy, 0);
                SetStatus("Cannot repair: app files not found. Restart ViceClipStudio.exe.", Color.IndianRed);
                return;
            }
            SetOpenReady(false);
            if (_repairBtn != null && !_repairBtn.IsDisposed) _repairBtn.Enabled = false;
            Thread t = new Thread((ThreadStart)delegate
            {
                try
                {
                    StopAllEngines();
                    _browserOpened = false;
                    SetStatus("Repairing environment via setup.ps1...", Amber);
                    SetProgress(20);
                    int code = RunPowerShellSetup();
                    if (code == 0)
                    {
                        StartWorkflow();
                    }
                    else
                    {
                        SetStatus("Repair failed (exit " + code + "). Check log below.", Color.IndianRed);
                    }
                }
                finally
                {
                    Interlocked.Exchange(ref _repairBusy, 0);
                    if (!_shuttingDown && !this.IsDisposed && _repairBtn != null)
                    {
                        try
                        {
                            this.BeginInvoke((MethodInvoker)delegate
                            {
                                if (!_repairBtn.IsDisposed) _repairBtn.Enabled = true;
                            });
                        }
                        catch { }
                    }
                }
            });
            t.IsBackground = true;
            t.Start();
        }

        private int RunPowerShellSetup()
        {
            string setupPs = Path.Combine(_rootDir, "setup.ps1");
            if (!File.Exists(setupPs))
            {
                LogLine("[FAIL] setup.ps1 not found at " + setupPs);
                return 1;
            }

            Regex stepRx = new Regex(@"^\s*(\d+)/(\d+)\s+");
            return RunCommandLogged(
                "powershell.exe",
                "-NoProfile -ExecutionPolicy Bypass -File \"" + setupPs + "\"",
                _rootDir,
                BuildRuntimePath(),
                stepRx
            );
        }

        private int RunCommandLogged(string exe, string args, string workDir, string pathEnv, Regex stepRx)
        {
            ProcessStartInfo psi = new ProcessStartInfo(exe, args);
            psi.WorkingDirectory = workDir;
            psi.UseShellExecute = false;
            psi.CreateNoWindow = true;
            psi.RedirectStandardOutput = true;
            psi.RedirectStandardError = true;
            psi.EnvironmentVariables["PATH"] = pathEnv;
            psi.EnvironmentVariables["PYTHONPATH"] = Path.Combine(_rootDir, "backend");

            using (Process p = new Process())
            {
                p.StartInfo = psi;
                DataReceivedEventHandler handler = delegate(object s, DataReceivedEventArgs e)
                {
                    if (e.Data == null) return;
                    LogLine(e.Data);
                    if (stepRx != null)
                    {
                        Match m = stepRx.Match(e.Data);
                        if (m.Success)
                        {
                            int stepNum;
                            int totalSteps;
                            if (int.TryParse(m.Groups[1].Value, out stepNum) &&
                                int.TryParse(m.Groups[2].Value, out totalSteps) &&
                                totalSteps > 0)
                            {
                                int pct = 25 + (int)((stepNum / (double)totalSteps) * 65.0);
                                if (pct > 92) pct = 92;
                                SetProgress(pct);
                            }
                        }
                    }
                };
                p.OutputDataReceived += handler;
                p.ErrorDataReceived += handler;
                p.Start();
                p.BeginOutputReadLine();
                p.BeginErrorReadLine();
                p.WaitForExit();
                return p.ExitCode;
            }
        }

        private Process StartManagedProcess(string exe, string args, string workDir, string pathEnv, string prefix)
        {
            ProcessStartInfo psi = new ProcessStartInfo(exe, args);
            psi.WorkingDirectory = workDir;
            psi.UseShellExecute = false;
            psi.CreateNoWindow = true;
            psi.RedirectStandardOutput = true;
            psi.RedirectStandardError = true;
            psi.EnvironmentVariables["PATH"] = pathEnv;
            psi.EnvironmentVariables["PYTHONPATH"] = Path.Combine(_rootDir, "backend");

            Process p = new Process();
            p.StartInfo = psi;
            p.OutputDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) LogLine(prefix + e.Data); };
            p.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) LogLine(prefix + e.Data); };
            p.Start();
            try
            {
                if (_childJob == null) _childJob = new ChildProcessJob();
                _childJob.AddProcess(p);
            }
            catch { }
            p.BeginOutputReadLine();
            p.BeginErrorReadLine();
            return p;
        }

        private void StopAllEngines()
        {
            KillTree(_frontendProc);
            KillTree(_backendProc);
            _frontendProc = null;
            _backendProc = null;
            if (_childJob != null)
            {
                try { _childJob.Dispose(); }
                catch { }
                _childJob = null;
            }
        }

        private static void KillTree(Process p)
        {
            if (p == null) return;
            try
            {
                if (!p.HasExited)
                {
                    ProcessStartInfo tk = new ProcessStartInfo("taskkill.exe", "/T /F /PID " + p.Id);
                    tk.UseShellExecute = false;
                    tk.CreateNoWindow = true;
                    using (Process k = Process.Start(tk))
                    {
                        if (k != null) k.WaitForExit(3000);
                    }
                    p.WaitForExit(2000);
                }
            }
            catch { }
            finally
            {
                try { p.Dispose(); }
                catch { }
            }
        }

        internal static bool IsTcpPortListening(string host, int port)
        {
            try
            {
                using (System.Net.Sockets.TcpClient tcp = new System.Net.Sockets.TcpClient())
                {
                    IAsyncResult ar = tcp.BeginConnect(host, port, null, null);
                    bool ok = ar.AsyncWaitHandle.WaitOne(400, false);
                    if (!ok) return false;
                    tcp.EndConnect(ar);
                    return true;
                }
            }
            catch
            {
                return false;
            }
        }

        internal static bool IsEndpointAlive(string loopbackHost, int port, string path)
        {
            try
            {
                if (port < 1 || port > 65535) return false;
                string safeHost = string.Equals(loopbackHost, "localhost", StringComparison.OrdinalIgnoreCase)
                    ? "localhost"
                    : "127.0.0.1";
                string safePath = (path ?? "/").StartsWith("/") ? (path ?? "/") : "/";
                Uri endpoint = new Uri(string.Format("http://{0}:{1}{2}", safeHost, port, safePath), UriKind.Absolute);
                if (!endpoint.IsLoopback) return false;

                HttpWebRequest req = WebRequest.CreateHttp(endpoint);
                req.Method = "GET";
                req.Timeout = 1500;
                req.AllowAutoRedirect = false;
                using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                {
                    if ((int)resp.StatusCode != 200) return false;
                    if (string.Equals(safePath, "/api/health", StringComparison.OrdinalIgnoreCase))
                    {
                        using (Stream stream = resp.GetResponseStream())
                        using (StreamReader sr = new StreamReader(stream, Encoding.UTF8))
                        {
                            string body = sr.ReadToEnd();
                            return body.IndexOf("VICECLIP STUDIO", StringComparison.OrdinalIgnoreCase) >= 0;
                        }
                    }
                    return true;
                }
            }
            catch
            {
                return false;
            }
        }

        private void OpenBrowser(string url)
        {
            try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); }
            catch { }
        }

        private void OpenOutputsFolder()
        {
            if (!Program.IsValidAppRoot(_rootDir)) return;
            string outClips = Path.Combine(_rootDir, "output", "clips");
            string target = Directory.Exists(outClips) ? outClips : _rootDir;
            try { Process.Start(new ProcessStartInfo(target) { UseShellExecute = true }); }
            catch { }
        }
    }

    internal sealed class ChildProcessJob : IDisposable
    {
        private IntPtr _handle;

        [StructLayout(LayoutKind.Sequential)]
        private struct JOBOBJECT_BASIC_LIMIT_INFORMATION
        {
            public Int64 PerProcessUserTimeLimit;
            public Int64 PerJobUserTimeLimit;
            public UInt32 LimitFlags;
            public UIntPtr MinimumWorkingSetSize;
            public UIntPtr MaximumWorkingSetSize;
            public UInt32 ActiveProcessLimit;
            public IntPtr Affinity;
            public UInt32 PriorityClass;
            public UInt32 SchedulingClass;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct IO_COUNTERS
        {
            public UInt64 ReadOperationCount;
            public UInt64 WriteOperationCount;
            public UInt64 OtherOperationCount;
            public UInt64 ReadTransferCount;
            public UInt64 WriteTransferCount;
            public UInt64 OtherTransferCount;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        {
            public JOBOBJECT_BASIC_LIMIT_INFORMATION BasicLimitInformation;
            public IO_COUNTERS IoInfo;
            public UIntPtr ProcessMemoryLimit;
            public UIntPtr JobMemoryLimit;
            public UIntPtr PeakProcessMemoryUsed;
            public UIntPtr PeakJobMemoryUsed;
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
        private static extern IntPtr CreateJobObject(IntPtr lpJobAttributes, string lpName);

        [DllImport("kernel32.dll")]
        private static extern bool SetInformationJobObject(IntPtr hJob, int infoType, IntPtr lpJobObjectInfo, uint cbJobObjectInfoLength);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool CloseHandle(IntPtr hObject);

        public ChildProcessJob()
        {
            _handle = CreateJobObject(IntPtr.Zero, null);
            if (_handle == IntPtr.Zero) return;

            JOBOBJECT_EXTENDED_LIMIT_INFORMATION info = new JOBOBJECT_EXTENDED_LIMIT_INFORMATION();
            info.BasicLimitInformation.LimitFlags = 0x2000; // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            int length = Marshal.SizeOf(typeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION));
            IntPtr ptr = Marshal.AllocHGlobal(length);
            try
            {
                Marshal.StructureToPtr(info, ptr, false);
                SetInformationJobObject(_handle, 9, ptr, (uint)length);
            }
            finally
            {
                Marshal.FreeHGlobal(ptr);
            }
        }

        public void AddProcess(Process proc)
        {
            if (_handle == IntPtr.Zero || proc == null || proc.HasExited) return;
            AssignProcessToJobObject(_handle, proc.Handle);
        }

        public void Dispose()
        {
            if (_handle != IntPtr.Zero)
            {
                CloseHandle(_handle);
                _handle = IntPtr.Zero;
            }
        }
    }

    internal static class InstallerCore
    {
        public static bool IsValidInstallDirectory(string targetDir)
        {
            if (string.IsNullOrWhiteSpace(targetDir)) return false;
            if (targetDir.IndexOfAny(new[] { '"', '&', '|', '%', ';', '\r', '\n', '>', '<' }) >= 0) return false;
            string fullRoot;
            try { fullRoot = Path.GetFullPath(targetDir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar); }
            catch { return false; }

            string pathRoot = (Path.GetPathRoot(fullRoot) ?? "").TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            if (string.Equals(fullRoot, pathRoot, StringComparison.OrdinalIgnoreCase)) return false;

            string[] protectedFolders = new[]
            {
                Environment.GetFolderPath(Environment.SpecialFolder.Windows),
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),
                Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
            };
            foreach (string pf in protectedFolders)
            {
                if (!string.IsNullOrEmpty(pf))
                {
                    string cleanPf = Path.GetFullPath(pf).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                    if (string.Equals(fullRoot, cleanPf, StringComparison.OrdinalIgnoreCase)) return false;
                }
            }
            return true;
        }

        public static void EnsureSelfInstalled(string targetDir, Action<string> log)
        {
            try
            {
                string selfExe = Path.GetFullPath(Application.ExecutablePath);
                string destExe = Path.GetFullPath(Path.Combine(targetDir, "ViceClipStudio.exe"));
                if (!string.Equals(selfExe, destExe, StringComparison.OrdinalIgnoreCase) && !File.Exists(destExe))
                {
                    File.Copy(selfExe, destExe, true);
                    if (log != null) log("[OK] Copied launcher to " + destExe);
                }
            }
            catch { }
        }

        public static void ExtractEmbeddedPayload(string targetDir, Action<string> log)
        {
            if (!IsValidInstallDirectory(targetDir))
            {
                throw new InvalidOperationException("Invalid target installation directory.");
            }
            string fullRoot = Path.GetFullPath(targetDir);
            Directory.CreateDirectory(fullRoot);
            string normalizedRoot = fullRoot.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar) + Path.DirectorySeparatorChar;

            Assembly asm = Assembly.GetExecutingAssembly();
            using (Stream zipStream = asm.GetManifestResourceStream("ViceClipPayload.zip"))
            {
                if (zipStream == null) throw new InvalidOperationException("Embedded payload ViceClipPayload.zip not found in executable.");
                using (ZipArchive archive = new ZipArchive(zipStream, ZipArchiveMode.Read))
                {
                    int extracted = 0;
                    foreach (ZipArchiveEntry entry in archive.Entries)
                    {
                        string rel = (entry.FullName ?? "").Replace('/', Path.DirectorySeparatorChar).TrimStart(Path.DirectorySeparatorChar);
                        if (string.IsNullOrEmpty(rel)) continue;
                        if (Path.IsPathRooted(rel) || rel.IndexOf("..", StringComparison.Ordinal) >= 0)
                        {
                            throw new InvalidOperationException("Blocked unsafe traversal archive entry: " + rel);
                        }

                        string destPath = Path.GetFullPath(Path.Combine(fullRoot, rel));
                        if (!destPath.StartsWith(normalizedRoot, StringComparison.OrdinalIgnoreCase))
                        {
                            throw new InvalidOperationException("Blocked unsafe archive entry path: " + rel);
                        }

                        if (entry.FullName.EndsWith("/") || entry.FullName.EndsWith("\\"))
                        {
                            Directory.CreateDirectory(destPath);
                            continue;
                        }

                        if (string.Equals(rel, ".env", StringComparison.OrdinalIgnoreCase) && File.Exists(destPath))
                        {
                            continue;
                        }

                        string parent = Path.GetDirectoryName(destPath);
                        if (!string.IsNullOrEmpty(parent)) Directory.CreateDirectory(parent);

                        entry.ExtractToFile(destPath, true);
                        extracted++;
                    }
                    if (log != null) log("[OK] Extracted " + extracted + " app files cleanly.");
                }
            }

            string selfExe = Path.GetFullPath(Application.ExecutablePath);
            string destExe = Path.GetFullPath(Path.Combine(fullRoot, "ViceClipStudio.exe"));
            if (!string.Equals(selfExe, destExe, StringComparison.OrdinalIgnoreCase))
            {
                File.Copy(selfExe, destExe, true);
                if (log != null) log("[OK] Installed ViceClipStudio.exe");
            }
        }

        public static void SaveOptionalEnvConfig(string installDir, string geminiKey, string cookiesBrowser)
        {
            if (!IsValidInstallDirectory(installDir))
            {
                throw new InvalidOperationException("Invalid target installation directory.");
            }
            string fullRoot = Path.GetFullPath(installDir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            Directory.CreateDirectory(fullRoot);
            string normalizedRoot = fullRoot + Path.DirectorySeparatorChar;
            string envFileName = Path.GetFileName(".env");
            string envPath = Path.GetFullPath(normalizedRoot + envFileName);
            if (!envPath.StartsWith(normalizedRoot, StringComparison.OrdinalIgnoreCase))
            {
                throw new InvalidOperationException("Blocked unsafe .env target path.");
            }

            List<string> lines = new List<string>();
            if (File.Exists(envPath))
            {
                lines.AddRange(File.ReadAllLines(envPath, new UTF8Encoding(false)));
            }

            string cleanKey = (geminiKey ?? "").Replace("\r", "").Replace("\n", "").Trim();
            if (!string.IsNullOrEmpty(cleanKey))
            {
                UpsertEnvLine(lines, "GEMINI_API_KEY", cleanKey);
            }

            string cleanBrowser = (cookiesBrowser ?? "").Trim().ToLowerInvariant();
            if (cleanBrowser == "firefox" || cleanBrowser == "chrome" || cleanBrowser == "edge" || cleanBrowser == "brave")
            {
                UpsertEnvLine(lines, "YTDLP_COOKIES_BROWSER", cleanBrowser);
            }

            File.WriteAllLines(envPath, lines.ToArray(), new UTF8Encoding(false));
        }

        private static void UpsertEnvLine(List<string> lines, string key, string value)
        {
            string prefix = key + "=";
            for (int i = 0; i < lines.Count; i++)
            {
                string trimmed = (lines[i] ?? "").TrimStart();
                if (trimmed.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                {
                    lines[i] = key + "=" + value;
                    return;
                }
            }
            lines.Add(key + "=" + value);
        }

        public static void RegisterUninstall(string installDir)
        {
            string launcherExe = Path.Combine(installDir, "ViceClipStudio.exe");
            string icoPath = Path.Combine(installDir, "installer", "viceclip.ico");
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\ViceClipStudio"))
            {
                if (key == null) return;
                key.SetValue("DisplayName", "ViceClip Studio");
                key.SetValue("DisplayVersion", "1.0.0");
                key.SetValue("Publisher", "ViceClip Studio Open Source");
                key.SetValue("InstallLocation", installDir);
                key.SetValue("DisplayIcon", File.Exists(icoPath) ? icoPath : launcherExe);
                key.SetValue("UninstallString", "\"" + launcherExe + "\" --uninstall");
                key.SetValue("URLInfoAbout", "https://github.com/smukulsaini369090-hub/viceclip-studio");
                key.SetValue("NoModify", 1, RegistryValueKind.DWord);
                key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
            }
        }

        public static void CreateShortcuts(string installDir)
        {
            string launcherExe = Path.Combine(installDir, "ViceClipStudio.exe");
            string icoPath = Path.Combine(installDir, "installer", "viceclip.ico");
            string desktopLnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "ViceClip Studio.lnk");
            string startMenuDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "ViceClip Studio");
            Directory.CreateDirectory(startMenuDir);

            CreateShortcut(desktopLnk, launcherExe, "", installDir, icoPath, "Launch ViceClip Studio AI Shorts Workstation");
            CreateShortcut(Path.Combine(startMenuDir, "ViceClip Studio.lnk"), launcherExe, "", installDir, icoPath, "Launch ViceClip Studio AI Shorts Workstation");
            CreateShortcut(Path.Combine(startMenuDir, "Uninstall ViceClip Studio.lnk"), launcherExe, "--uninstall", installDir, icoPath, "Uninstall ViceClip Studio");
        }

        private static void CreateShortcut(string shortcutPath, string targetPath, string arguments, string workDir, string iconPath, string description)
        {
            Type shellType = Type.GetTypeFromProgID("WScript.Shell");
            if (shellType == null) return;
            object shell = Activator.CreateInstance(shellType);
            object sc = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { shortcutPath });
            Type scType = sc.GetType();
            scType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, sc, new object[] { targetPath });
            scType.InvokeMember("Arguments", BindingFlags.SetProperty, null, sc, new object[] { arguments ?? "" });
            scType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, sc, new object[] { workDir });
            scType.InvokeMember("Description", BindingFlags.SetProperty, null, sc, new object[] { description });
            if (!string.IsNullOrEmpty(iconPath) && File.Exists(iconPath))
            {
                scType.InvokeMember("IconLocation", BindingFlags.SetProperty, null, sc, new object[] { iconPath + ",0" });
            }
            scType.InvokeMember("Save", BindingFlags.InvokeMethod, null, sc, null);
        }
    }

    internal static class Program
    {
        internal static bool IsValidAppRoot(string dir)
        {
            if (string.IsNullOrWhiteSpace(dir)) return false;
            try
            {
                string full = Path.GetFullPath(dir);
                return File.Exists(Path.Combine(full, "backend", "app", "main.py")) &&
                       File.Exists(Path.Combine(full, "setup.ps1"));
            }
            catch
            {
                return false;
            }
        }

        internal static string ResolveAppRoot(string exeDir)
        {
            List<string> candidates = new List<string>();
            if (!string.IsNullOrWhiteSpace(exeDir))
            {
                candidates.Add(exeDir);
                try
                {
                    DirectoryInfo parent = Directory.GetParent(exeDir);
                    if (parent != null) candidates.Add(parent.FullName);
                }
                catch { }
                candidates.Add(Path.Combine(exeDir, "ViceClip-Studio"));
            }

            try
            {
                using (RegistryKey key = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\ViceClipStudio"))
                {
                    if (key != null)
                    {
                        string regLoc = key.GetValue("InstallLocation") as string;
                        if (!string.IsNullOrWhiteSpace(regLoc)) candidates.Add(regLoc);
                    }
                }
            }
            catch { }

            string localDefault = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "ViceClip-Studio"
            );
            candidates.Add(localDefault);

            foreach (string c in candidates)
            {
                if (IsValidAppRoot(c))
                {
                    try { return Path.GetFullPath(c); }
                    catch { return c; }
                }
            }
            return null;
        }

        [DllImport("user32.dll")]
        private static extern bool SetProcessDPIAware();

        [STAThread]
        private static int Main(string[] args)
        {
            try { SetProcessDPIAware(); } catch { }

            string exeDir = Path.GetDirectoryName(Path.GetFullPath(Application.ExecutablePath)) ?? Directory.GetCurrentDirectory();
            bool uninstall = false;
            bool silent = false;
            bool extractOnly = false;
            string dirArg = null;

            for (int i = 0; i < args.Length; i++)
            {
                string a = (args[i] ?? "").Trim().ToLowerInvariant();
                if (a == "--version" || a == "-v" || a == "--help" || a == "-h")
                {
                    Console.WriteLine("ViceClipStudio Launcher v1.0.0 (" + exeDir + ")");
                    return 0;
                }
                if (a == "--uninstall") uninstall = true;
                if (a == "--silent" || a == "/s") silent = true;
                if (a == "--extract-only") extractOnly = true;
                if (a == "--dir" && i + 1 < args.Length)
                {
                    dirArg = args[++i];
                }
            }

            if (uninstall)
            {
                return RunUninstall(exeDir, silent);
            }

            if (extractOnly)
            {
                if (string.IsNullOrEmpty(dirArg))
                {
                    Console.Error.WriteLine("Missing --dir <path> for --extract-only.");
                    return 2;
                }
                InstallerCore.ExtractEmbeddedPayload(dirArg, delegate(string m) { Console.WriteLine(m); });
                return 0;
            }

            string resolvedRoot = ResolveAppRoot(exeDir);
            string launchRoot = resolvedRoot ?? Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "ViceClip-Studio"
            );
            bool hasStatic =
                File.Exists(Path.Combine(launchRoot, "backend", "webui", "index.html")) ||
                File.Exists(Path.Combine(launchRoot, "frontend", "out", "index.html"));
            string studioUrl = hasStatic ? "http://127.0.0.1:8000" : "http://localhost:3000";

            bool createdNew;
            using (Mutex mutex = new Mutex(true, "Local\\ViceClipStudioLauncherMutex", out createdNew))
            {
                if (!createdNew)
                {
                    bool running = resolvedRoot != null &&
                        LauncherForm.IsEndpointAlive("127.0.0.1", 8000, "/api/health") &&
                        (hasStatic || LauncherForm.IsEndpointAlive("localhost", 3000, "/"));
                    if (running)
                    {
                        try { Process.Start(new ProcessStartInfo(studioUrl) { UseShellExecute = true }); } catch { }
                    }
                    else
                    {
                        MessageBox.Show(
                            "ViceClip Studio launcher is already open. Complete setup or wait for LIVE status.",
                            "ViceClip Studio",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Information
                        );
                    }
                    return 0;
                }
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new LauncherForm(exeDir, resolvedRoot));
                return 0;
            }
        }

        private static bool IsSafeUninstallDirectory(string installDir)
        {
            if (string.IsNullOrWhiteSpace(installDir)) return false;
            if (installDir.IndexOfAny(new[] { '"', '&', '|', '%', ';', '\r', '\n', '>', '<' }) >= 0) return false;
            string fullRoot;
            try { fullRoot = Path.GetFullPath(installDir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar); }
            catch { return false; }

            string pathRoot = (Path.GetPathRoot(fullRoot) ?? "").TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            if (string.Equals(fullRoot, pathRoot, StringComparison.OrdinalIgnoreCase)) return false;

            string[] protectedFolders = new[]
            {
                Environment.GetFolderPath(Environment.SpecialFolder.Windows),
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),
                Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
            };
            foreach (string pf in protectedFolders)
            {
                if (!string.IsNullOrEmpty(pf))
                {
                    string cleanPf = Path.GetFullPath(pf).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                    if (string.Equals(fullRoot, cleanPf, StringComparison.OrdinalIgnoreCase)) return false;
                }
            }
            return File.Exists(Path.Combine(fullRoot, "backend", "app", "main.py"));
        }

        private static int RunUninstall(string installDir, bool silent)
        {
            if (!IsSafeUninstallDirectory(installDir))
            {
                if (!silent)
                {
                    MessageBox.Show(
                        "Safety check stopped uninstall: invalid or non-ViceClip Studio directory:\n" + installDir,
                        "Uninstall ViceClip Studio",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                }
                return 2;
            }

            if (!silent)
            {
                DialogResult res = MessageBox.Show(
                    "Uninstall ViceClip Studio from:\n" + installDir + "\n\nThis removes the app, shortcuts, and Windows entry.",
                    "Uninstall ViceClip Studio",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Question
                );
                if (res != DialogResult.Yes) return 0;
            }

            try
            {
                string desktopLnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "ViceClip Studio.lnk");
                if (File.Exists(desktopLnk)) File.Delete(desktopLnk);

                string startMenuDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "ViceClip Studio");
                if (Directory.Exists(startMenuDir)) Directory.Delete(startMenuDir, true);

                Registry.CurrentUser.DeleteSubKeyTree(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\ViceClipStudio", false);
            }
            catch { }

            if (!silent)
            {
                try
                {
                    string batPath = Path.Combine(Path.GetTempPath(), "viceclip_cleanup_" + Guid.NewGuid().ToString("N") + ".cmd");
                    string script = "@echo off\r\ntimeout /t 2 /nobreak >nul\r\nrmdir /s /q \"" + installDir + "\"\r\ndel \"%~f0\"\r\n";
                    File.WriteAllText(batPath, script, Encoding.ASCII);
                    ProcessStartInfo psi = new ProcessStartInfo("cmd.exe", "/c \"" + batPath + "\"");
                    psi.CreateNoWindow = true;
                    psi.UseShellExecute = false;
                    Process.Start(psi);
                }
                catch { }
            }
            return 0;
        }
    }
}
