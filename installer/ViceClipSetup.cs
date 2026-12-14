using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

namespace ViceClipSetup
{
    public class SetupForm : Form
    {
        private readonly TextBox _dirBox;
        private readonly Button _browseBtn;
        private readonly CheckBox _shortcutChk;
        private readonly CheckBox _launchChk;
        private readonly ProgressBar _progressBar;
        private readonly Label _stageLabel;
        private readonly Button _detailsBtn;
        private readonly TextBox _logBox;
        private readonly Button _installBtn;
        private readonly Button _closeBtn;

        private volatile bool _isRunning = false;
        private bool _detailsVisible = false;

        private static readonly Color BgDark = Color.FromArgb(9, 9, 11);
        private static readonly Color CardBg = Color.FromArgb(24, 24, 27);
        private static readonly Color BorderCol = Color.FromArgb(63, 63, 70);
        private static readonly Color Amber = Color.FromArgb(245, 158, 11);
        private static readonly Color Emerald = Color.FromArgb(16, 185, 129);
        private static readonly Color TextMain = Color.FromArgb(250, 250, 250);
        private static readonly Color TextMuted = Color.FromArgb(161, 161, 170);

        public SetupForm()
        {
            this.Text = "ViceClip Studio — Easy 1-Click Installer";
            this.Size = new Size(640, 360);
            this.MinimumSize = new Size(580, 340);
            this.StartPosition = FormStartPosition.CenterScreen;
            this.BackColor = BgDark;
            this.ForeColor = TextMain;
            this.Font = new Font("Segoe UI", 9.5f);

            try { this.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

            Label title = new Label();
            title.Text = "VICECLIP STUDIO  —  1-CLICK INSTALL";
            title.Font = new Font("Segoe UI Semibold", 13.5f);
            title.ForeColor = Amber;
            title.Location = new Point(24, 18);
            title.AutoSize = true;
            this.Controls.Add(title);

            Label sub = new Label();
            sub.Text = "Automatically sets up AI Shorts creation on your PC (works with NVIDIA GPU or standard laptops).";
            sub.Font = new Font("Segoe UI", 9f);
            sub.ForeColor = TextMuted;
            sub.Location = new Point(24, 48);
            sub.Size = new Size(580, 20);
            this.Controls.Add(sub);

            Label dirLbl = new Label();
            dirLbl.Text = "App Folder (no admin password needed):";
            dirLbl.Font = new Font("Segoe UI", 8.5f);
            dirLbl.ForeColor = TextMuted;
            dirLbl.Location = new Point(24, 82);
            dirLbl.AutoSize = true;
            this.Controls.Add(dirLbl);

            string defaultDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "ViceClip-Studio"
            );

            _dirBox = new TextBox();
            _dirBox.Text = defaultDir;
            _dirBox.BackColor = CardBg;
            _dirBox.ForeColor = TextMain;
            _dirBox.BorderStyle = BorderStyle.FixedSingle;
            _dirBox.Font = new Font("Consolas", 8.5f);
            _dirBox.Location = new Point(24, 102);
            _dirBox.Size = new Size(482, 24);
            _dirBox.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
            this.Controls.Add(_dirBox);

            _browseBtn = new Button();
            _browseBtn.Text = "Change...";
            _browseBtn.Location = new Point(514, 101);
            _browseBtn.Size = new Size(88, 25);
            _browseBtn.FlatStyle = FlatStyle.Flat;
            _browseBtn.FlatAppearance.BorderColor = BorderCol;
            _browseBtn.BackColor = CardBg;
            _browseBtn.ForeColor = TextMain;
            _browseBtn.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            _browseBtn.Click += delegate { BrowseFolder(); };
            this.Controls.Add(_browseBtn);

            _shortcutChk = new CheckBox();
            _shortcutChk.Text = "Add Desktop & Start Menu icon";
            _shortcutChk.Checked = true;
            _shortcutChk.ForeColor = TextMain;
            _shortcutChk.Location = new Point(24, 138);
            _shortcutChk.AutoSize = true;
            this.Controls.Add(_shortcutChk);

            _launchChk = new CheckBox();
            _launchChk.Text = "Open ViceClip Studio automatically when ready";
            _launchChk.Checked = true;
            _launchChk.ForeColor = TextMain;
            _launchChk.Location = new Point(24, 162);
            _launchChk.AutoSize = true;
            this.Controls.Add(_launchChk);

            _stageLabel = new Label();
            _stageLabel.Text = "Ready — click the yellow button below to install.";
            _stageLabel.Font = new Font("Segoe UI Semibold", 9.5f);
            _stageLabel.ForeColor = Amber;
            _stageLabel.Location = new Point(24, 196);
            _stageLabel.Size = new Size(440, 22);
            this.Controls.Add(_stageLabel);

            _detailsBtn = new Button();
            _detailsBtn.Text = "Show setup details";
            _detailsBtn.Location = new Point(470, 193);
            _detailsBtn.Size = new Size(132, 24);
            _detailsBtn.FlatStyle = FlatStyle.Flat;
            _detailsBtn.FlatAppearance.BorderColor = BorderCol;
            _detailsBtn.BackColor = CardBg;
            _detailsBtn.ForeColor = TextMuted;
            _detailsBtn.Font = new Font("Segoe UI", 8f);
            _detailsBtn.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            _detailsBtn.Click += delegate { ToggleDetails(!_detailsVisible); };
            this.Controls.Add(_detailsBtn);

            _progressBar = new ProgressBar();
            _progressBar.Minimum = 0;
            _progressBar.Maximum = 100;
            _progressBar.Value = 0;
            _progressBar.Location = new Point(24, 224);
            _progressBar.Size = new Size(578, 14);
            _progressBar.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
            this.Controls.Add(_progressBar);

            _logBox = new TextBox();
            _logBox.Multiline = true;
            _logBox.ReadOnly = true;
            _logBox.ScrollBars = ScrollBars.Vertical;
            _logBox.BackColor = CardBg;
            _logBox.ForeColor = TextMain;
            _logBox.BorderStyle = BorderStyle.FixedSingle;
            _logBox.Font = new Font("Consolas", 8f);
            _logBox.Location = new Point(24, 248);
            _logBox.Size = new Size(578, 146);
            _logBox.Visible = false;
            _logBox.Anchor = AnchorStyles.Top | AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right;
            this.Controls.Add(_logBox);

            _installBtn = new Button();
            _installBtn.Text = "Install && Start ViceClip Studio";
            _installBtn.Location = new Point(24, 260);
            _installBtn.Size = new Size(256, 40);
            _installBtn.FlatStyle = FlatStyle.Flat;
            _installBtn.FlatAppearance.BorderColor = Amber;
            _installBtn.BackColor = Amber;
            _installBtn.ForeColor = BgDark;
            _installBtn.Font = new Font("Segoe UI Semibold", 9.5f);
            _installBtn.Cursor = Cursors.Hand;
            _installBtn.Anchor = AnchorStyles.Bottom | AnchorStyles.Left;
            _installBtn.Click += delegate { BeginInstall(); };
            this.Controls.Add(_installBtn);

            _closeBtn = new Button();
            _closeBtn.Text = "Close";
            _closeBtn.Location = new Point(502, 260);
            _closeBtn.Size = new Size(100, 40);
            _closeBtn.FlatStyle = FlatStyle.Flat;
            _closeBtn.FlatAppearance.BorderColor = BorderCol;
            _closeBtn.BackColor = CardBg;
            _closeBtn.ForeColor = TextMain;
            _closeBtn.Anchor = AnchorStyles.Bottom | AnchorStyles.Right;
            _closeBtn.Click += delegate { this.Close(); };
            this.Controls.Add(_closeBtn);
        }

        private void ToggleDetails(bool show)
        {
            _detailsVisible = show;
            _logBox.Visible = show;
            _detailsBtn.Text = show ? "Hide setup details" : "Show setup details";
            this.Size = show ? new Size(this.Width, 510) : new Size(this.Width, 360);
        }

        private void BrowseFolder()
        {
            using (FolderBrowserDialog dlg = new FolderBrowserDialog())
            {
                dlg.Description = "Choose folder to install ViceClip Studio";
                dlg.SelectedPath = _dirBox.Text;
                if (dlg.ShowDialog() == DialogResult.OK && !string.IsNullOrEmpty(dlg.SelectedPath))
                {
                    _dirBox.Text = dlg.SelectedPath;
                }
            }
        }

        private void Log(string msg)
        {
            if (this.IsDisposed) return;
            try
            {
                this.BeginInvoke((MethodInvoker)delegate
                {
                    if (_logBox.IsDisposed) return;
                    _logBox.AppendText(msg + Environment.NewLine);
                });
            }
            catch { }
        }

        private void SetProgress(int pct, string status, Color color)
        {
            if (this.IsDisposed) return;
            try
            {
                this.BeginInvoke((MethodInvoker)delegate
                {
                    if (_progressBar.IsDisposed) return;
                    _progressBar.Value = Math.Max(0, Math.Min(100, pct));
                    _stageLabel.Text = status;
                    _stageLabel.ForeColor = color;
                });
            }
            catch { }
        }

        private void RevealDetailsOnError()
        {
            if (this.IsDisposed) return;
            try
            {
                this.BeginInvoke((MethodInvoker)delegate
                {
                    if (!_detailsVisible) ToggleDetails(true);
                });
            }
            catch { }
        }

        private void SetControlsBusy(bool busy, string installBtnText)
        {
            if (this.IsDisposed) return;
            try
            {
                this.BeginInvoke((MethodInvoker)delegate
                {
                    _dirBox.Enabled = !busy;
                    _browseBtn.Enabled = !busy;
                    _shortcutChk.Enabled = !busy;
                    _launchChk.Enabled = !busy;
                    _installBtn.Enabled = !busy;
                    if (installBtnText != null) _installBtn.Text = installBtnText;
                });
            }
            catch { }
        }

        private void BeginInstall()
        {
            if (_isRunning) return;
            string installDir = (_dirBox.Text ?? "").Trim();
            if (!InstallerCore.IsValidInstallDirectory(installDir))
            {
                MessageBox.Show("Please choose a dedicated ViceClip Studio subfolder (avoid drive roots, system folders, or special shell characters).", "ViceClip Studio Setup", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            bool makeShortcuts = _shortcutChk.Checked;
            bool autoLaunch = _launchChk.Checked;

            _isRunning = true;
            _logBox.Clear();
            SetControlsBusy(true, "Installing...");

            Thread worker = new Thread((ThreadStart)delegate
            {
                ExecuteInstall(installDir, makeShortcuts, autoLaunch);
            });
            worker.IsBackground = true;
            worker.Start();
        }

        private static string FriendlyStageLabel(int stepNum, int totalSteps)
        {
            if (totalSteps == 4)
            {
                if (stepNum == 1) return "Step 1 of 4: Preparing Python runtime...";
                if (stepNum == 2) return "Step 2 of 4: Installing AI video & speech engine...";
                if (stepNum == 3) return "Step 3 of 4: Setting up FFmpeg video encoder...";
                if (stepNum == 4) return "Step 4 of 4: Finishing Studio UI & shortcuts...";
            }
            return "Step " + stepNum + " of " + totalSteps + ": Installing components...";
        }

        private void ExecuteInstall(string installDir, bool makeShortcuts, bool autoLaunch)
        {
            try
            {
                SetProgress(8, "Unpacking ViceClip Studio files...", Amber);
                Log("[EXTRACT] Installing into: " + installDir);
                InstallerCore.ExtractEmbeddedPayload(installDir, delegate(string m) { Log(m); });

                SetProgress(16, "Adding Desktop & Start Menu shortcuts...", Amber);
                InstallerCore.RegisterUninstall(installDir);
                if (makeShortcuts)
                {
                    InstallerCore.CreateShortcuts(installDir);
                    Log("[OK] Created Desktop & Start Menu shortcuts.");
                }

                SetProgress(22, "Step 1 of 4: Preparing Python runtime...", Amber);
                Log("[SETUP] Running setup.ps1 (first install downloads Python/AI packages automatically)...");

                string logFile = Path.Combine(installDir, "setup_install.log");
                StringBuilder logAccum = new StringBuilder();
                Regex stepRx = new Regex(@"^\s*(\d+)/(\d+)\s+(.+)$");

                string setupScript = Path.Combine(installDir, "setup.ps1");
                ProcessStartInfo psi = new ProcessStartInfo(
                    "powershell.exe",
                    "-NoProfile -ExecutionPolicy Bypass -File \"" + setupScript + "\""
                );
                psi.WorkingDirectory = installDir;
                psi.UseShellExecute = false;
                psi.CreateNoWindow = true;
                psi.RedirectStandardOutput = true;
                psi.RedirectStandardError = true;

                int exitCode;
                using (Process p = new Process())
                {
                    p.StartInfo = psi;
                    DataReceivedEventHandler handler = delegate(object s, DataReceivedEventArgs e)
                    {
                        if (e.Data == null) return;
                        string line = e.Data;
                        lock (logAccum) { logAccum.AppendLine(line); }
                        Log(line);

                        Match m = stepRx.Match(line);
                        if (m.Success)
                        {
                            int stepNum;
                            int totalSteps;
                            if (int.TryParse(m.Groups[1].Value, out stepNum) && int.TryParse(m.Groups[2].Value, out totalSteps) && totalSteps > 0)
                            {
                                int pct = 20 + (int)((stepNum / (double)totalSteps) * 76.0);
                                if (pct > 96) pct = 96;
                                SetProgress(pct, FriendlyStageLabel(stepNum, totalSteps), Amber);
                            }
                        }
                    };
                    p.OutputDataReceived += handler;
                    p.ErrorDataReceived += handler;
                    p.Start();
                    p.BeginOutputReadLine();
                    p.BeginErrorReadLine();
                    p.WaitForExit();
                    exitCode = p.ExitCode;
                }

                try { File.WriteAllText(logFile, logAccum.ToString(), new UTF8Encoding(false)); } catch { }

                if (exitCode != 0)
                {
                    SetProgress(0, "Setup paused or hit an error (code " + exitCode + "). Details below.", Color.IndianRed);
                    Log("[FAIL] setup.ps1 exited with code " + exitCode + ". Saved log: " + logFile);
                    RevealDetailsOnError();
                    SetControlsBusy(false, "Retry Install");
                    _isRunning = false;
                    return;
                }

                SetProgress(100, "Installed & Ready! Starting ViceClip Studio...", Emerald);
                Log("[DONE] Installation complete!");

                string launcherExe = Path.Combine(installDir, "ViceClipStudio.exe");
                if (autoLaunch && File.Exists(launcherExe))
                {
                    Process.Start(new ProcessStartInfo(launcherExe)
                    {
                        WorkingDirectory = installDir,
                        UseShellExecute = true
                    });
                }

                SetControlsBusy(false, "Reinstall / Repair");
                _isRunning = false;
            }
            catch (Exception ex)
            {
                Log("[ERROR] " + ex.ToString());
                SetProgress(0, "Installation error: " + ex.Message, Color.IndianRed);
                RevealDetailsOnError();
                SetControlsBusy(false, "Retry Install");
                _isRunning = false;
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
                if (zipStream == null) throw new InvalidOperationException("Embedded payload ViceClipPayload.zip not found.");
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
                    if (log != null) log("[OK] Extracted " + extracted + " files cleanly.");
                }
            }

            using (Stream launcherStream = asm.GetManifestResourceStream("ViceClipLauncher.exe"))
            {
                if (launcherStream == null) throw new InvalidOperationException("Embedded launcher ViceClipLauncher.exe not found.");
                string launcherOut = Path.Combine(fullRoot, "ViceClipStudio.exe");
                using (FileStream fs = new FileStream(launcherOut, FileMode.Create, FileAccess.Write, FileShare.None))
                {
                    launcherStream.CopyTo(fs);
                }
                if (log != null) log("[OK] Installed ViceClipStudio.exe");
            }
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
        [DllImport("user32.dll")]
        private static extern bool SetProcessDPIAware();

        [STAThread]
        private static int Main(string[] args)
        {
            try { SetProcessDPIAware(); } catch { }

            bool extractOnly = false;
            string dirArg = null;
            for (int i = 0; i < args.Length; i++)
            {
                string a = (args[i] ?? "").Trim().ToLowerInvariant();
                if (a == "--version" || a == "-v" || a == "--help" || a == "-h")
                {
                    Console.WriteLine("ViceClip-Studio-Setup v1.0.0");
                    return 0;
                }
                if (a == "--extract-only") extractOnly = true;
                if (a == "--dir" && i + 1 < args.Length)
                {
                    dirArg = args[++i];
                }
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

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new SetupForm());
            return 0;
        }
    }
}
