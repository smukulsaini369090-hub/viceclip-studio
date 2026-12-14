using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

namespace ViceClipLauncher
{
    public class LauncherForm : Form
    {
        private readonly string _rootDir;
        private readonly bool _singlePortMode;
        private readonly string _studioUrl;
        private readonly Label _statusLabel;
        private readonly TextBox _logBox;
        private readonly Button _openBtn;
        private readonly Button _outputsBtn;
        private readonly Button _repairBtn;
        private readonly Button _exitBtn;

        private Process _backendProc;
        private Process _frontendProc;
        private volatile bool _shuttingDown = false;
        private volatile bool _browserOpened = false;

        private static readonly Color BgDark = Color.FromArgb(9, 9, 11);
        private static readonly Color CardBg = Color.FromArgb(24, 24, 27);
        private static readonly Color BorderCol = Color.FromArgb(63, 63, 70);
        private static readonly Color Amber = Color.FromArgb(245, 158, 11);
        private static readonly Color Emerald = Color.FromArgb(16, 185, 129);
        private static readonly Color TextMain = Color.FromArgb(250, 250, 250);
        private static readonly Color TextMuted = Color.FromArgb(161, 161, 170);

        public LauncherForm(string rootDir)
        {
            _rootDir = rootDir;
            _singlePortMode =
                File.Exists(Path.Combine(_rootDir, "backend", "webui", "index.html")) ||
                File.Exists(Path.Combine(_rootDir, "frontend", "out", "index.html"));
            _studioUrl = _singlePortMode ? "http://127.0.0.1:8000" : "http://localhost:3000";

            this.Text = "ViceClip Studio";
            this.Size = new Size(560, 400);
            this.MinimumSize = new Size(500, 360);
            this.StartPosition = FormStartPosition.CenterScreen;
            this.BackColor = BgDark;
            this.ForeColor = TextMain;
            this.Font = new Font("Segoe UI", 9.5f);

            string icoPath = Path.Combine(_rootDir, "installer", "viceclip.ico");
            if (File.Exists(icoPath))
            {
                try { this.Icon = new Icon(icoPath); } catch { }
            }
            else
            {
                try { this.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
            }

            Label title = new Label();
            title.Text = "VICECLIP STUDIO  ·  AI SHORTS WORKSTATION";
            title.Font = new Font("Segoe UI Semibold", 11.5f);
            title.ForeColor = TextMain;
            title.Location = new Point(20, 16);
            title.AutoSize = true;
            this.Controls.Add(title);

            _statusLabel = new Label();
            _statusLabel.Text = "Starting ViceClip Studio...";
            _statusLabel.Font = new Font("Segoe UI Semibold", 9.5f);
            _statusLabel.ForeColor = Amber;
            _statusLabel.Location = new Point(20, 44);
            _statusLabel.Size = new Size(500, 22);
            this.Controls.Add(_statusLabel);

            Label pathLabel = new Label();
            pathLabel.Text = "Studio URL: " + _studioUrl + "  ·  Folder: " + _rootDir;
            pathLabel.Font = new Font("Consolas", 8f);
            pathLabel.ForeColor = TextMuted;
            pathLabel.Location = new Point(20, 68);
            pathLabel.Size = new Size(500, 18);
            this.Controls.Add(pathLabel);

            _logBox = new TextBox();
            _logBox.Multiline = true;
            _logBox.ReadOnly = true;
            _logBox.ScrollBars = ScrollBars.Vertical;
            _logBox.BackColor = CardBg;
            _logBox.ForeColor = TextMain;
            _logBox.BorderStyle = BorderStyle.FixedSingle;
            _logBox.Font = new Font("Consolas", 8.5f);
            _logBox.Location = new Point(20, 94);
            _logBox.Size = new Size(504, 198);
            _logBox.Anchor = AnchorStyles.Top | AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right;
            this.Controls.Add(_logBox);

            int btnY = 306;
            _openBtn = CreateButton("Open Studio", 20, btnY, 130, true);
            _openBtn.Click += delegate { OpenBrowser(_studioUrl); };
            _openBtn.Anchor = AnchorStyles.Bottom | AnchorStyles.Left;
            this.Controls.Add(_openBtn);

            _outputsBtn = CreateButton("Saved Shorts", 160, btnY, 120, false);
            _outputsBtn.Click += delegate { OpenOutputsFolder(); };
            _outputsBtn.Anchor = AnchorStyles.Bottom | AnchorStyles.Left;
            this.Controls.Add(_outputsBtn);

            _repairBtn = CreateButton("Repair Setup", 290, btnY, 118, false);
            _repairBtn.Click += delegate { RunRepairSetupAsync(); };
            _repairBtn.Anchor = AnchorStyles.Bottom | AnchorStyles.Left;
            this.Controls.Add(_repairBtn);

            _exitBtn = CreateButton("Quit App", 418, btnY, 106, false);
            _exitBtn.Click += delegate { this.Close(); };
            _exitBtn.Anchor = AnchorStyles.Bottom | AnchorStyles.Right;
            this.Controls.Add(_exitBtn);

            this.FormClosing += delegate
            {
                _shuttingDown = true;
                StopAllEngines();
            };

            this.Shown += delegate
            {
                Thread t = new Thread((ThreadStart)StartWorkflow);
                t.IsBackground = true;
                t.Start();
            };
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

        private void LogLine(string msg)
        {
            if (_shuttingDown || this.IsDisposed) return;
            try
            {
                this.BeginInvoke((MethodInvoker)delegate
                {
                    if (_logBox.IsDisposed) return;
                    if (_logBox.Lines.Length > 400)
                    {
                        _logBox.Text = string.Join(Environment.NewLine, _logBox.Lines, _logBox.Lines.Length - 200, 200) + Environment.NewLine;
                    }
                    _logBox.AppendText(msg + Environment.NewLine);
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
                if (IsEndpointAlive("127.0.0.1", 8000, "/api/health") && (_singlePortMode || IsEndpointAlive("localhost", 3000, "/")))
                {
                    LogLine("[OK] ViceClip Studio is already running.");
                    SetStatus("Running cleanly at " + _studioUrl, Emerald);
                    OpenBrowser(_studioUrl);
                    return;
                }

                string venvPy = Path.Combine(_rootDir, ".venv", "Scripts", "python.exe");
                if (!File.Exists(venvPy))
                {
                    SetStatus("First-time setup required — configuring app...", Amber);
                    LogLine("[INFO] .venv not found. Running setup...");
                    int setupCode = RunPowerShellSetup();
                    if (setupCode != 0)
                    {
                        SetStatus("Setup failed (exit " + setupCode + "). Check log below.", Color.IndianRed);
                        return;
                    }
                }

                string runtimePath = BuildRuntimePath();
                SetStatus("Starting ViceClip Studio...", Amber);
                LogLine("[START] Booting single-port Studio engine on http://127.0.0.1:8000 ...");
                _backendProc = StartManagedProcess(
                    venvPy,
                    "-m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000",
                    _rootDir,
                    runtimePath,
                    "[APP] "
                );

                if (!_singlePortMode)
                {
                    string frontendDir = Path.Combine(_rootDir, "frontend");
                    string buildId = Path.Combine(frontendDir, ".next", "BUILD_ID");
                    if (!File.Exists(buildId) && File.Exists(Path.Combine(frontendDir, "package.json")))
                    {
                        SetStatus("Building UI (dev fallback)...", Amber);
                        RunCommandLogged("cmd.exe", "/c npm run build", frontendDir, runtimePath);
                    }
                    string feArgs = File.Exists(buildId) ? "/c npm run start" : "/c npm run dev";
                    LogLine("[START] Booting Next.js UI on http://localhost:3000 ...");
                    _frontendProc = StartManagedProcess("cmd.exe", feArgs, frontendDir, runtimePath, "[UI]  ");
                }

                bool backendReady = false;
                bool frontendReady = _singlePortMode;
                for (int i = 0; i < 60; i++)
                {
                    if (_shuttingDown) return;
                    if (!backendReady) backendReady = IsEndpointAlive("127.0.0.1", 8000, "/api/health");
                    if (!frontendReady) frontendReady = IsEndpointAlive("localhost", 3000, "/");
                    if (backendReady && frontendReady) break;
                    Thread.Sleep(500);
                }

                if (backendReady)
                {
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
                LogLine("[ERROR] " + ex.Message);
                SetStatus("Startup error — see log below.", Color.IndianRed);
            }
        }

        private void RunRepairSetupAsync()
        {
            Thread t = new Thread((ThreadStart)delegate
            {
                StopAllEngines();
                _browserOpened = false;
                int code = RunPowerShellSetup();
                if (code == 0) StartWorkflow();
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
            return RunCommandLogged(
                "powershell.exe",
                "-NoProfile -ExecutionPolicy Bypass -File \"" + setupPs + "\"",
                _rootDir,
                BuildRuntimePath()
            );
        }

        private int RunCommandLogged(string exe, string args, string workDir, string pathEnv)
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
                p.OutputDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) LogLine(e.Data); };
                p.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) LogLine(e.Data); };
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
                }
            }
            catch { }
        }

        private static bool IsEndpointAlive(string loopbackHost, int port, string path)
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
                    return (int)resp.StatusCode >= 200 && (int)resp.StatusCode < 500;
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
            string outClips = Path.Combine(_rootDir, "output", "clips");
            string target = Directory.Exists(outClips) ? outClips : _rootDir;
            try { Process.Start(new ProcessStartInfo(target) { UseShellExecute = true }); }
            catch { }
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

            string exeDir = Path.GetDirectoryName(Path.GetFullPath(Application.ExecutablePath)) ?? Directory.GetCurrentDirectory();

            bool silent = false;
            bool uninstall = false;
            for (int i = 0; i < args.Length; i++)
            {
                string a = (args[i] ?? "").Trim().ToLowerInvariant();
                if (a == "--version" || a == "-v" || a == "--help" || a == "-h")
                {
                    Console.WriteLine("ViceClipStudio Launcher v1.0.0 (" + exeDir + ")");
                    return 0;
                }
                if (a == "--uninstall") uninstall = true;
                if (a == "--silent") silent = true;
            }

            if (uninstall)
            {
                return RunUninstall(exeDir, silent);
            }

            bool hasStatic =
                File.Exists(Path.Combine(exeDir, "backend", "webui", "index.html")) ||
                File.Exists(Path.Combine(exeDir, "frontend", "out", "index.html"));
            string studioUrl = hasStatic ? "http://127.0.0.1:8000" : "http://localhost:3000";

            bool createdNew;
            using (Mutex mutex = new Mutex(true, "Local\\ViceClipStudioLauncherMutex", out createdNew))
            {
                if (!createdNew)
                {
                    try { Process.Start(new ProcessStartInfo(studioUrl) { UseShellExecute = true }); } catch { }
                    return 0;
                }
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new LauncherForm(exeDir));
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
