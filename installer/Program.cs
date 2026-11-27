using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace ToriiMessengerSetup
{
    internal static class Program
    {
        // .NET Framework 4.8's "Release" number (4.8 on every Windows). Setup needs it; Windows 7 and 8 often have only 4.0
        // to 4.7, where it used to crash at once (CLR20r3), since they run it anyway on the same runtime.
        private const int Net48Release = 528040;
        // Microsoft's own offline installer, kept on our server and served over plain HTTP too, which Windows 7's browser
        // reaches when Microsoft's pages need newer TLS than it has.
        private const string Net48Url = "http://msn.shikkesora.com/installers/dotnet/ndp48-x86-x64-allos-enu.exe";

        [STAThread]
        private static int Main(string[] args)
        {
            // Only .NET 4.0 types here: anything newer is in Run, which isn't loaded until 4.8 is there.
            if (!HasNet48())
            {
                var answer = MessageBox.Show(
                    "Torii Messenger Setup needs Microsoft .NET Framework 4.8, which this computer doesn't have yet. It's free, " +
                    "from Microsoft (Windows 7 needs Service Pack 1 for it).\n\nDownload it now? Install it, restart if it asks, " +
                    "then run Setup again.",
                    "Torii Messenger Setup", MessageBoxButtons.YesNo, MessageBoxIcon.Information);
                if (answer == DialogResult.Yes)
                {
                    AddMicrosoftRoot("MicRooCerAut2011.crt", MicrosoftRoot2011Thumbprint);
                    AddMicrosoftRoot("MicRooCerAut2010.crt", MicrosoftRoot2010Thumbprint);
                    try
                    {
                        System.Diagnostics.Process.Start(Net48Url);
                    }
                    catch (Exception)
                    {
                        MessageBox.Show("Open this address in your browser:\n\n" + Net48Url, "Torii Messenger Setup");
                    }
                }
                return 1;
            }
            return Run(args);
        }

        // Microsoft's roots that .NET 4.8's installer chains to: Root Certificate Authority 2011 for its signature, 2010
        // for its timestamp. Windows 7 gets them from Windows Update; without updates the installer stops with "a
        // certificate chain ... terminated in a root certificate which is not trusted", then "the timestamp signature
        // and/or certificate could not be verified". Setup carries them (exported from Windows' own trusted roots) and
        // adds each only when it is exactly that one.
        internal const string MicrosoftRoot2011Thumbprint = "8F43288AD272F3103B6FB1428485EA3014C0BCFE";
        internal const string MicrosoftRoot2010Thumbprint = "3B1EFD3A66EA28B16697394703A72CA340A05BD5";

        /// <summary>Adds the root certificate embedded as <paramref name="resource"/> to the computer's trusted roots, when it is exactly that one.</summary>
        internal static void AddMicrosoftRoot(string resource, string thumbprint)
        {
            try
            {
                byte[] data;
                using (var stream = typeof(Program).Assembly.GetManifestResourceStream(resource))
                {
                    if (stream == null)
                        return;
                    data = new byte[stream.Length];
                    stream.Read(data, 0, data.Length);
                }
                var cert = new System.Security.Cryptography.X509Certificates.X509Certificate2(data);
                if (!string.Equals(cert.Thumbprint, thumbprint, StringComparison.OrdinalIgnoreCase))
                    return;
                var store = new System.Security.Cryptography.X509Certificates.X509Store(
                    System.Security.Cryptography.X509Certificates.StoreName.Root,
                    System.Security.Cryptography.X509Certificates.StoreLocation.LocalMachine);
                store.Open(System.Security.Cryptography.X509Certificates.OpenFlags.ReadWrite);
                try
                {
                    if (store.Certificates.Find(System.Security.Cryptography.X509Certificates.X509FindType.FindByThumbprint, thumbprint, false).Count == 0)
                        store.Add(cert);
                }
                finally
                {
                    store.Close();
                }
            }
            catch (Exception)
            {
                // The installer then says what's wrong itself.
            }
        }

        private static bool HasNet48()
        {
            try
            {
                using (var key = Microsoft.Win32.Registry.LocalMachine.OpenSubKey(@"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full"))
                    return key != null && key.GetValue("Release") is int release && release >= Net48Release;
            }
            catch (Exception)
            {
                return true;
            }
        }

        [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
        private static int Run(string[] args)
        {
            // For checking the patch without Messenger: copies <src> to <dst> with an import of kernel32.dll!GetTickCount.
            if (args.Length == 3 && args[0] == "--test-import")
            {
                File.WriteAllBytes(args[2], Patcher.AddImport(File.ReadAllBytes(args[1]), "kernel32.dll", "GetTickCount"));
                return 0;
            }
            // Signature check only (exit 0 = Microsoft-signed).
            if (args.Length == 2 && args[0] == "--check-signature")
                return Signature.IsSignedByMicrosoft(args[1]) ? 0 : 1;

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new SetupForm());
            return 0;
        }
    }

    internal sealed class SetupForm : Form
    {
        private readonly Label _text;
        private readonly Label _status;
        private readonly MsnProgressBar _bar;
        private readonly Button _go, _cancel;
        private readonly CheckBox _start;
        private readonly ComboBox _choices, _language;
        private readonly Label _hint;
        private string _firstExe;

        public SetupForm()
        {
            // The look of 2005's MSN Messenger 7.5 setup: a grey wizard page with a blue picture down the left,
            // Tahoma 8, an etched line over the buttons.
            Text = "Torii Messenger Setup";
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            MinimizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            ClientSize = new Size(520, 330);
            Font = new Font("Tahoma", 8.25f);
            BackColor = SystemColors.Control;
            AutoScaleMode = AutoScaleMode.Dpi;
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);

            var side = new Panel { Location = new Point(0, 0), Size = new Size(150, 282) };
            side.Paint += PaintSide;
            Controls.Add(side);

            var installed = Setup.FindInstalled();
            Controls.Add(new Label
            {
                Location = new Point(166, 14), Size = new Size(338, 42),
                Font = new Font("Verdana", 12f, FontStyle.Bold),
                Text = installed.Count > 0 ? "Connect Messenger to Torii" : "Welcome to Torii Messenger Setup",
            });
            var messengers = installed.Where(Setup.IsMessengerExe).ToList();
            var supported = messengers.Where(Setup.IsSupported).ToList();
            _text = new Label
            {
                Location = new Point(166, 62), Size = new Size(338, 86),
                Text = installed.Count == 0
                    ? "This installs Messenger (Microsoft's own installers) and points it at Torii (" +
                      Setup.Server + "). You'll need an @" + Setup.Server + " address: get one at https://" + Setup.Server + "/\r\n\r\nWhich one?"
                    : supported.Count == 0
                        ? "Found " + string.Join(" and ", messengers.Select(Setup.Describe)) + ", which Torii doesn't work with.\r\n\r\n" +
                          "Uninstall it (Settings, Apps), then run Setup again to install MSN Messenger 7.5 or Windows Live Messenger 2009."
                        : "Found " + string.Join(" and ", supported.Select(Setup.Describe)) +
                          ".\r\n\r\nSetup will point it at Torii (" + Setup.Server + "). Your original file is kept, and Messenger closes while this happens.",
            };
            Controls.Add(_text);

            if (installed.Count == 0)
            {
                // Every Messenger Torii works with, 7.5 picked; a line under it says anything worth knowing first.
                _choices = new ComboBox { Location = new Point(166, 150), Size = new Size(212, 21), DropDownStyle = ComboBoxStyle.DropDownList, MaxDropDownItems = 12, DropDownWidth = 338 };
                _choices.Items.AddRange(Setup.Choices);
                _choices.SelectedIndex = 0;
                Controls.Add(_choices);
                // Its language: what Microsoft made that version in (WLM 2009 48, MSN 7.5 26, the rest English), Windows' own first.
                _language = new ComboBox { Location = new Point(384, 150), Size = new Size(120, 21), DropDownStyle = ComboBoxStyle.DropDownList, MaxDropDownItems = 16, DropDownWidth = 220 };
                Controls.Add(_language);
                void FillLanguages()
                {
                    var languages = Setup.LanguagesFor((Setup.Choice)_choices.SelectedItem);
                    _language.Items.Clear();
                    _language.Items.AddRange(languages);
                    _language.SelectedItem = Setup.WindowsLanguage(languages);
                    _language.Enabled = languages.Length > 1;
                }
                _choices.SelectedIndexChanged += (_, __) => FillLanguages();
                FillLanguages();
                _hint = new Label { Location = new Point(166, 174), Size = new Size(338, 26), ForeColor = SystemColors.GrayText };
                Controls.Add(_hint);
                _choices.SelectedIndexChanged += (_, __) => _hint.Text = Hint((Setup.Choice)_choices.SelectedItem);
                _hint.Text = Hint(Setup.Choices[0]);
            }

            _bar = new MsnProgressBar { Location = new Point(166, 202), Size = new Size(338, 16) };
            Controls.Add(_bar);
            _status = new Label { Location = new Point(166, 221), Size = new Size(338, 24) };
            Controls.Add(_status);

            _start = new CheckBox { Text = "Start Messenger when done", Location = new Point(166, 246), AutoSize = true, Checked = true };
            Controls.Add(_start);

            Controls.Add(new Label { Location = new Point(0, 282), Size = new Size(520, 2), BorderStyle = BorderStyle.Fixed3D });

            _go = new Button { Text = installed.Count > 0 ? "&Set up" : "&Install", Location = new Point(346, 296), Size = new Size(75, 23) };
            _go.Click += async (_, __) => await GoAsync();
            // Nothing to set up with a Messenger Torii doesn't work with: they uninstall it first.
            _go.Enabled = installed.Count == 0 || supported.Count > 0;
            Controls.Add(_go);
            AcceptButton = _go;
            _cancel = new Button { Text = "Cancel", Location = new Point(429, 296), Size = new Size(75, 23) };
            _cancel.Click += (_, __) => Close();
            Controls.Add(_cancel);
            CancelButton = _cancel;
        }

        private async System.Threading.Tasks.Task GoAsync()
        {
            if (_firstExe != null)
            {
                Close();
                return;
            }
            _go.Enabled = _cancel.Enabled = false;
            var setup = new Setup(
                // Invoke, not BeginInvoke: each step is shown before Setup goes on, so none lands after "All done".
                text => Invoke((Action)(() => _status.Text = text)),
                percent => Invoke((Action)(() => _bar.Value = Math.Max(0, Math.Min(100, percent)))),
                (Setup.Choice)_choices?.SelectedItem,
                (Setup.Language)_language?.SelectedItem);
            if (_choices != null)
                _choices.Enabled = _language.Enabled = false;
            try
            {
                var exes = await setup.RunAsync();
                _firstExe = exes.First(e => IsMessenger(e));
                _text.Text = "All done!\r\n\r\n" +
                             (setup.RestartNeeded ? "Restart Windows first: Microsoft's TLS update for Windows 7 needs it. Then sign" : "Sign") +
                             " in with your @" + Setup.Server + " address and your Messenger password " +
                             "(the one you set on the site, not your Torii password).";
                _status.Text = "Messenger now connects to Torii.";
                _go.Text = "&Finish";
                _go.Enabled = true;
                _cancel.Visible = false;
                // Messenger can't sign in until Windows has restarted.
                if (_start.Checked && !setup.RestartNeeded)
                    System.Diagnostics.Process.Start(_firstExe);
            }
            catch (Exception e)
            {
                _status.Text = "";
                _bar.Value = 0;
                MessageBox.Show(this, e is SetupException ? e.Message : e.ToString(), "Torii Messenger Setup", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                _go.Enabled = _cancel.Enabled = true;
            }
        }

        /// <summary>What to know about a version before installing it, for the line under the list.</summary>
        private static string Hint(Setup.Choice choice)
        {
            switch (choice.Kind)
            {
                case Setup.Kind.Wlm2009 when Setup.WindowsBuild() >= 26100:
                    return "The newest look. On this Windows (11 24H2 or newer) Setup adds Torii's fix for 2009's contact list too.";
                case Setup.Kind.Wlm2009:
                    return "The newest look, with your Torii avatar as its picture.";
                case Setup.Kind.Inf:
                    return "An early one, for fun: chat and contacts only. Only one of MSN 1 to 4 at a time.";
                default:
                    return choice.Name.StartsWith("MSN Messenger 7.5", StringComparison.Ordinal)
                        ? "The classic, and the one to pick if unsure: games, winks, your osu! map as now playing."
                        : "Messenger " + choice.Note + ".";
            }
        }

        /// <summary>Messenger itself (msnmsgr.exe, or MSN 1-4's msmsgs.exe), not WLM 2009's wlcomm.exe helper.</summary>
        private static bool IsMessenger(string exe) =>
            exe.EndsWith("msnmsgr.exe", StringComparison.OrdinalIgnoreCase) || exe.EndsWith("msmsgs.exe", StringComparison.OrdinalIgnoreCase);

        private void PaintSide(object sender, PaintEventArgs e)
        {
            // messenger.msn.com's 2005 header (the shark fin with the buddies) on top, its blue fading down to the
            // site's pale #d1e2fe, a few soft rings and the name.
            var panel = (Panel)sender;
            var g = e.Graphics;
            var r = panel.ClientRectangle;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.AntiAliasGridFit;
            var below = new Rectangle(0, SharkFin.Height, r.Width, r.Height - SharkFin.Height);
            using (var bg = new LinearGradientBrush(below, Color.FromArgb(0x0f, 0x66, 0x9f), Color.FromArgb(0xd1, 0xe2, 0xfe), 90f))
                g.FillRectangle(bg, below);
            using (var ring = new Pen(Color.FromArgb(45, 255, 255, 255), 10f))
            {
                g.DrawEllipse(ring, -60, 150, 190, 190);
                g.DrawEllipse(ring, 80, 20, 120, 120);
            }
            // The header: the picture, then its last column stretched to the panel's edge, as the site's sfr.gif does.
            g.InterpolationMode = InterpolationMode.NearestNeighbor;
            g.PixelOffsetMode = PixelOffsetMode.Half;
            g.DrawImage(SharkFin, 0, 0, SharkFin.Width, SharkFin.Height);
            g.DrawImage(SharkFin, new Rectangle(SharkFin.Width, 0, r.Width - SharkFin.Width, SharkFin.Height),
                new Rectangle(SharkFin.Width - 1, 0, 1, SharkFin.Height), GraphicsUnit.Pixel);
            var center = new StringFormat { Alignment = StringAlignment.Center };
            using (var title = new Font("Trebuchet MS", 15f, FontStyle.Bold))
            using (var shadow = new SolidBrush(Color.FromArgb(90, 0, 0x20, 0x50)))
            {
                g.DrawString("Torii", title, shadow, new RectangleF(1, 81, r.Width, 30), center);
                g.DrawString("Torii", title, Brushes.White, new RectangleF(0, 80, r.Width, 30), center);
            }
            using (var sub = new Font("Trebuchet MS", 11f))
                g.DrawString("Messenger", sub, Brushes.White, new RectangleF(0, 108, r.Width, 22), center);
            using (var small = new Font("Tahoma", 7f))
            using (var ink = new SolidBrush(Color.FromArgb(0x06, 0x4d, 0x9f)))
                g.DrawString(Setup.Server, small, ink, new RectangleF(0, r.Height - 20, r.Width, 14), center);
        }

        private static readonly Image SharkFin = Image.FromStream(typeof(SetupForm).Assembly.GetManifestResourceStream("sf.gif"));
    }
}
