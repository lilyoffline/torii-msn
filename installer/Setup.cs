using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Threading.Tasks;

namespace ToriiMessengerSetup
{
    /// <summary>The install itself, step by step, reporting progress as text.</summary>
    public sealed class Setup
    {
        public const string Server = "msn.shikkesora.com";

        // Microsoft's installers, on our own server (copied from the Internet Archive: tools/fetch_installers.sh).
        // Each one is checked for Microsoft's signature before it runs, wherever it came from.
        private const string Installers = "https://" + Server + "/installers/setup/";

        /// <summary>How a version's installer is run.</summary>
        public enum Kind
        {
            /// <summary>MSN 1-4: a self-extracting package (IExpress) that installs with an .inf; run quietly.</summary>
            Inf,
            /// <summary>MSN 5 to WLM 8.1: a self-extracting package holding MsnMsgs.msi; unpacked, then the .msi installed.</summary>
            WrappedMsi,
            /// <summary>WLM 8.5: the .msi itself.</summary>
            Msi,
            /// <summary>WLM 2009: Windows Live's packages, then Messenger's.</summary>
            Wlm2009,
        }

        /// <summary>A Messenger Setup can install.</summary>
        public sealed class Choice
        {
            public Choice(string name, string note, Kind kind, string url = null)
            {
                Name = name;
                Note = note;
                Kind = kind;
                Url = url;
            }

            public string Name { get; }
            public string Note { get; }
            public Kind Kind { get; }
            public string Url { get; }
            public override string ToString() => Name + "  (" + Note + ")";
        }

        /// <summary>Every Messenger Torii works with, the two best first. Microsoft's English (US) installers.</summary>
        public static readonly Choice[] Choices =
        {
            new Choice("MSN Messenger 7.5", "2005, the classic", Kind.WrappedMsi, Installers + "Install_MSN_Messenger.exe"),
            new Choice("Windows Live Messenger 2009", "the last one", Kind.Wlm2009),
            new Choice("Windows Live Messenger 8.5", "2007", Kind.Msi, Installers + "wlm85/wlmsetup.msi"),
            new Choice("Windows Live Messenger 8.1", "2006", Kind.WrappedMsi, Installers + "wlm81/Install_Messenger_nous.exe"),
            new Choice("MSN Messenger 7.0", "2005", Kind.WrappedMsi, Installers + "msn7/INSTALL_MSN_MESSENGER_NT.EXE"),
            new Choice("MSN Messenger 6.2", "2004", Kind.WrappedMsi, Installers + "msn6/MsnMessenger6.2.0208.exe"),
            new Choice("MSN Messenger 5.0", "2002", Kind.WrappedMsi, Installers + "msn5/Setup95.exe"),
            new Choice("MSN Messenger 4.7", "2002, for fun", Kind.Inf, Installers + "msn4/mmssetup.exe"),
            new Choice("MSN Messenger 3.6", "2000, for fun", Kind.Inf, Installers + "msn3/mmssetup.exe"),
            new Choice("MSN Messenger 2.2", "1999, for fun", Kind.Inf, Installers + "msn2/mmssetup.exe"),
            new Choice("MSN Messenger 1.0", "1999, the first; type just your name", Kind.Inf, Installers + "msn1/mmssetup.exe"),
        };

        // Windows Live Messenger 2009 (14.0.8117.416, its last build): Microsoft's own packages, installed in the order
        // Windows Live Essentials did: the C runtime, the Windows Live Communications Platform (Contacts.msi:
        // wlcomm.exe, which does the signing in), Windows Live Call, then Messenger. Messenger.msi brings the rest
        // itself (its own Windows Live ID sign-in, the VC9 runtime); checked against the full Essentials 2009.
        private static readonly (string Name, string Url)[] Wlm2009Packages =
        {
            ("the Visual C++ runtime", Installers + "crt.msi"),
            ("Windows Live Communications Platform", Installers + "Contacts.msi"),
            ("Windows Live Call", Installers + "wlc.msi"),
            ("Windows Live Messenger 2009", Installers + "Messenger.msi"),
        };

        /// <summary>
        /// Whether Torii works with this Messenger: MSN 1-4 (msmsgs.exe), MSN 5-7.5, WLM 8.x, and WLM 2009 from its release
        /// (14.0.8000 on). Not the 2009 betas, nor 2011 and newer (they need parts Setup doesn't install, and Escargot
        /// doesn't speak their protocol).
        /// </summary>
        public static bool IsSupported(string exe)
        {
            if (exe.EndsWith("msmsgs.exe", StringComparison.OrdinalIgnoreCase))
                return true;
            var v = FileVersionInfo.GetVersionInfo(exe);
            if (v.FileMajorPart >= 5 && v.FileMajorPart <= 8)
                return true;
            return v.FileMajorPart == 14 && v.FileBuildPart >= 8000;
        }

        private readonly Action<string> _status;
        private readonly Action<int> _progress;
        private readonly Choice _choice;
        private readonly Language _language;

        public Setup(Action<string> status, Action<int> progress, Choice choice = null, Language language = null)
        {
            _status = status;
            _progress = progress;
            _choice = choice ?? Choices[0];
            _language = language ?? English;
        }

        /// <summary>A language Messenger comes in: its code (as on our server, tools/fetch_installers.sh) and its own name.</summary>
        public sealed class Language
        {
            public Language(string code, string name, string english)
            {
                Code = code;
                Name = name;
                English = english;
            }

            public string Code { get; }
            public string Name { get; }
            public string English { get; }
            public override string ToString() => Name == English ? Name : Name + " (" + English + ")";
        }

        public static readonly Language English = new Language("en", "English", "English");

        // Every language Microsoft made WLM 2009 in (its translated Messenger.msi; the rest is the same for all).
        private static readonly Language[] Wlm2009Languages =
        {
            English,
            new Language("ar", "العربية", "Arabic"), new Language("eu", "Euskara", "Basque"), new Language("bg", "Български", "Bulgarian"),
            new Language("ca", "Català", "Catalan"), new Language("zh-CN", "简体中文", "Chinese, Simplified"),
            new Language("zh-TW", "繁體中文", "Chinese, Traditional"), new Language("hr", "Hrvatski", "Croatian"),
            new Language("cs", "Čeština", "Czech"), new Language("da", "Dansk", "Danish"), new Language("nl", "Nederlands", "Dutch"),
            new Language("et", "Eesti", "Estonian"), new Language("fi", "Suomi", "Finnish"), new Language("fr", "Français", "French"),
            new Language("de", "Deutsch", "German"), new Language("el", "Ελληνικά", "Greek"), new Language("gu", "ગુજરાતી", "Gujarati"),
            new Language("he", "עברית", "Hebrew"), new Language("hi", "हिन्दी", "Hindi"), new Language("hu", "Magyar", "Hungarian"),
            new Language("id", "Bahasa Indonesia", "Indonesian"), new Language("it", "Italiano", "Italian"), new Language("ja", "日本語", "Japanese"),
            new Language("kn", "ಕನ್ನಡ", "Kannada"), new Language("ko", "한국어", "Korean"), new Language("lv", "Latviešu", "Latvian"),
            new Language("lt", "Lietuvių", "Lithuanian"), new Language("ms", "Bahasa Melayu", "Malay"), new Language("ml", "മലയാളം", "Malayalam"),
            new Language("mr", "मराठी", "Marathi"), new Language("nb", "Norsk (bokmål)", "Norwegian"), new Language("pl", "Polski", "Polish"),
            new Language("pt-BR", "Português (Brasil)", "Portuguese, Brazil"), new Language("pt-PT", "Português (Portugal)", "Portuguese, Portugal"),
            new Language("ro", "Română", "Romanian"), new Language("ru", "Русский", "Russian"), new Language("sr-Cyrl", "Српски", "Serbian, Cyrillic"),
            new Language("sr-Latn", "Srpski", "Serbian, Latin"), new Language("sk", "Slovenčina", "Slovak"), new Language("sl", "Slovenščina", "Slovenian"),
            new Language("es", "Español", "Spanish"), new Language("sv", "Svenska", "Swedish"), new Language("ta", "தமிழ்", "Tamil"),
            new Language("te", "తెలుగు", "Telugu"), new Language("th", "ไทย", "Thai"), new Language("tr", "Türkçe", "Turkish"),
            new Language("uk", "Українська", "Ukrainian"), new Language("vi", "Tiếng Việt", "Vietnamese"),
        };

        // MSN Messenger 7.5's languages (the final build where Microsoft made one, else the newest there is).
        private static readonly string[] Msn75Codes =
            { "en", "ar", "zh-CN", "zh-TW", "cs", "da", "nl", "fi", "fr", "de", "el", "he", "hu", "it", "ja", "ko", "nb", "pl", "pt-BR", "pt-PT", "ru", "sk", "sl", "es", "sv", "tr" };

        /// <summary>The languages a version comes in (just English for most).</summary>
        public static Language[] LanguagesFor(Choice choice)
        {
            if (choice.Kind == Kind.Wlm2009)
                return Wlm2009Languages;
            if (IsMsn75(choice))
                return Wlm2009Languages.Where(l => Msn75Codes.Contains(l.Code)).ToArray();
            return new[] { English };
        }

        private static bool IsMsn75(Choice choice) => choice.Name.StartsWith("MSN Messenger 7.5", StringComparison.Ordinal);

        /// <summary>The one of these matching Windows' own language, else English.</summary>
        public static Language WindowsLanguage(Language[] languages) => LanguageFor(System.Globalization.CultureInfo.CurrentUICulture, languages);

        /// <summary>The one of these matching a culture (Windows' own, or an installed Messenger's), else English.</summary>
        private static Language LanguageFor(System.Globalization.CultureInfo culture, Language[] languages)
        {
            var name = culture.Name;
            var two = culture.TwoLetterISOLanguageName == "no" ? "nb" : culture.TwoLetterISOLanguageName;
            return languages.FirstOrDefault(l => l.Code.Equals(name, StringComparison.OrdinalIgnoreCase))
                ?? languages.FirstOrDefault(l => l.Code.StartsWith(two + "-", StringComparison.OrdinalIgnoreCase) && name.StartsWith(two, StringComparison.OrdinalIgnoreCase) &&
                                                 (two != "zh" && two != "pt" && two != "sr"))
                ?? languages.FirstOrDefault(l => l.Code.Equals(two, StringComparison.OrdinalIgnoreCase))
                ?? (two == "pt" ? languages.FirstOrDefault(l => l.Code == "pt-BR") : null)
                ?? English;
        }

        /// <summary>This choice's installer in the language picked (Setup's own English one for English).</summary>
        private string InstallerUrl =>
            _language.Code != "en" && IsMsn75(_choice) ? Installers + "lang/msn75/" + _language.Code + ".exe" : _choice.Url;

        /// <summary>WLM 2009's packages, with Messenger.msi in the language picked.</summary>
        private (string Name, string Url)[] Wlm2009PackagesInLanguage =>
            Wlm2009Packages.Select(p => p.Url.EndsWith("/Messenger.msi", StringComparison.Ordinal) && _language.Code != "en"
                ? (p.Name + " (" + _language.English + ")", Installers + "lang/wlm2009/" + _language.Code + ".msi")
                : p).ToArray();

        /// <summary>Messenger exes already on this PC (MSN 1-4 msmsgs.exe, MSN 5-7.5, WLM 8.x/2009), and WLM 2009's contacts helper.</summary>
        public static List<string> FindInstalled()
        {
            var roots = new[]
            {
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
            }.Where(r => !string.IsNullOrEmpty(r)).Distinct();
            var found = new List<string>();
            foreach (var root in roots)
            {
                foreach (var rel in new[] { @"Messenger\msmsgs.exe", @"MSN Messenger\msnmsgr.exe", @"Windows Live\Messenger\msnmsgr.exe", @"Windows Live\Contacts\wlcomm.exe" })
                {
                    var path = Path.Combine(root, rel);
                    if (File.Exists(path) && !found.Contains(path, StringComparer.OrdinalIgnoreCase))
                        found.Add(path);
                }
            }
            return found;
        }

        /// <summary>Messenger itself (msnmsgr.exe, or MSN 1-4's msmsgs.exe), not WLM 2009's wlcomm.exe helper.</summary>
        public static bool IsMessengerExe(string exe) =>
            exe.EndsWith("msnmsgr.exe", StringComparison.OrdinalIgnoreCase) || exe.EndsWith("msmsgs.exe", StringComparison.OrdinalIgnoreCase);

        public static string Describe(string exe)
        {
            var info = FileVersionInfo.GetVersionInfo(exe);
            return (string.IsNullOrEmpty(info.ProductName) ? Path.GetFileName(exe) : info.ProductName) + " " + info.ProductVersion;
        }

        public async Task<List<string>> RunAsync()
        {
            var exes = FindInstalled();
            if (exes.Count == 0)
            {
                if (_choice.Kind == Kind.Wlm2009)
                    await Install2009Async().ConfigureAwait(false);
                else
                    await InstallAsync().ConfigureAwait(false);
                exes = FindInstalled();
                if (exes.Count == 0)
                    throw new SetupException(_choice.Name + " didn't install. Try its installer yourself (msn.shikkesora.com/download), then run Setup again.");
            }

            _status("Closing Messenger…");
            foreach (var process in Process.GetProcessesByName("msnmsgr").Concat(Process.GetProcessesByName("msmsgs")).Concat(Process.GetProcessesByName("wlcomm")))
            {
                try
                {
                    process.Kill();
                    process.WaitForExit(5000);
                }
                catch (Exception) { /* already gone */ }
            }

            var unsupported = exes.Where(e => IsMessengerExe(e) && !IsSupported(e)).ToList();
            exes = exes.Except(unsupported).ToList();
            if (!exes.Any(IsMessengerExe))
                throw new SetupException(Describe(unsupported[0]) + " isn't one Torii works with. Uninstall it (Settings, Apps), then run Setup again to install MSN Messenger 7.5 or Windows Live Messenger 2009.");

            foreach (var exe in exes.Where(IsMessengerExe))
                await RepairIfMixedAsync(exe).ConfigureAwait(false);

            foreach (var exe in exes)
            {
                _status("Pointing " + Describe(exe) + " at Torii…");
                try
                {
                    Patcher.Patch(exe, Server);
                }
                catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
                {
                    throw new SetupException("Couldn't change " + exe + ": " + e.Message);
                }
            }

            if (WindowsBuild() >= 26100 && exes.Any(e => IsMessengerExe(e) && FileVersionInfo.GetVersionInfo(e).FileMajorPart == 14))
                AddEsentFix(exes);
            if (IsWindows7())
                await PrepareWindows7Async().ConfigureAwait(false);
            _progress(100);
            return exes;
        }

        /// <summary>Set when Windows needs a restart before Messenger can sign in (Windows 7's TLS update).</summary>
        public bool RestartNeeded { get; private set; }

        public static bool IsWindows7()
        {
            var build = WindowsBuild();
            return build >= 7600 && build <= 7601;
        }

        private const string IsrgRootX1Thumbprint = "CABD2A79A1076A31F21D253635CB039D4329A5E8";

        /// <summary>
        /// Windows 7 without updates can't sign Messenger in (error 80048862): the sign-in goes over HTTPS through
        /// WinHTTP, which there speaks only TLS 1.0 (msn.shikkesora.com needs 1.2) and doesn't know Let's Encrypt's root.
        /// Setup adds the root, installs Microsoft's KB3140245 (TLS 1.1 and 1.2 for WinHTTP; from our server, checked
        /// for Microsoft's signature) when it's missing, and turns 1.1 and 1.2 on for WinHTTP, Schannel and WinINet.
        /// </summary>
        private async Task PrepareWindows7Async()
        {
            _status("Preparing Windows 7 for secure sign-in…");
            Program.AddMicrosoftRoot("ISRGRootX1.crt", IsrgRootX1Thumbprint);
            // The update is signed under these, which Windows 7 without updates lacks too.
            Program.AddMicrosoftRoot("MicRooCerAut2011.crt", Program.MicrosoftRoot2011Thumbprint);
            Program.AddMicrosoftRoot("MicRooCerAut2010.crt", Program.MicrosoftRoot2010Thumbprint);

            if (!HasWinHttpTls12())
            {
                var name = Environment.Is64BitOperatingSystem ? "windows6.1-kb3140245-x64.msu" : "windows6.1-kb3140245-x86.msu";
                var work = Path.Combine(Path.GetTempPath(), "ToriiMessengerSetup");
                Directory.CreateDirectory(work);
                var msu = Path.Combine(work, name);
                _status("Downloading Microsoft's TLS update for Windows 7 (KB3140245)…");
                ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
                using (var web = new WebClient())
                {
                    web.Headers[HttpRequestHeader.UserAgent] = "ToriiMessengerSetup/1.0";
                    try
                    {
                        await DownloadAsync(web, "https://" + Server + "/installers/win7/" + name, msu).ConfigureAwait(false);
                    }
                    catch (WebException e)
                    {
                        throw new SetupException("Messenger is set up, but Windows 7's TLS update (KB3140245) couldn't be downloaded: " + e.Message +
                                                 "\r\n\r\nRun Setup again to retry. Without it Messenger can't sign in (error 80048862).");
                    }
                }
                if (!Signature.IsSignedByMicrosoft(msu))
                    throw new SetupException("The downloaded Windows 7 update isn't signed by Microsoft, so it wasn't installed.");
                _status("Installing Microsoft's TLS update for Windows 7 (this can take a few minutes)…");
                var code = await RunAsync(Path.Combine(Environment.SystemDirectory, "wusa.exe"), "\"" + msu + "\" /quiet /norestart").ConfigureAwait(false);
                // 0 installed; 3010 installed, wants a restart; 0x240006 already there; 0x80240017 not for this Windows
                // (a newer update already has it).
                if (code == 0 || code == 3010)
                    RestartNeeded = true;
                else if (code != 0x240006 && code != unchecked((int)0x80240017))
                    throw new SetupException("Messenger is set up, but Windows 7's TLS update (KB3140245) stopped with code 0x" + code.ToString("X8") +
                                             ". Windows Update has to be allowed to run (the service, not the downloads). Without the update Messenger can't sign in (error 80048862).");
            }
            EnableTls12();
        }

        /// <summary>WinHTTP with KB3140245 or newer (6.1.7601.23375), which can do TLS 1.2 by default once told to.</summary>
        private static bool HasWinHttpTls12()
        {
            try
            {
                var info = FileVersionInfo.GetVersionInfo(Path.Combine(Environment.SystemDirectory, "winhttp.dll"));
                return info.FileBuildPart > 7601 || (info.FileBuildPart == 7601 && info.FilePrivatePart >= 23375);
            }
            catch (Exception)
            {
                return false;
            }
        }

        /// <summary>TLS 1.1 and 1.2 added (never anything taken away) to WinHTTP's defaults (both registry views:
        /// Messenger is 32-bit), Schannel's client side, and the user's Internet Options (WinINet, MSN 7.5).</summary>
        private static void EnableTls12()
        {
            const int tls11And12 = 0x200 | 0x800;
            try
            {
                foreach (var version in new[] { "TLS 1.1", "TLS 1.2" })
                {
                    using (var key = Microsoft.Win32.Registry.LocalMachine.CreateSubKey(@"SYSTEM\CurrentControlSet\Control\SecurityProviders\SCHANNEL\Protocols\" + version + @"\Client"))
                    {
                        key.SetValue("DisabledByDefault", 0, Microsoft.Win32.RegistryValueKind.DWord);
                        key.SetValue("Enabled", 1, Microsoft.Win32.RegistryValueKind.DWord);
                    }
                }
                foreach (var view in new[] { Microsoft.Win32.RegistryView.Registry64, Microsoft.Win32.RegistryView.Registry32 })
                {
                    using (var hklm = Microsoft.Win32.RegistryKey.OpenBaseKey(Microsoft.Win32.RegistryHive.LocalMachine, view))
                    using (var key = hklm.CreateSubKey(@"SOFTWARE\Microsoft\Windows\CurrentVersion\Internet Settings\WinHttp"))
                    {
                        // Unset means SSL 3 and TLS 1.0 (0xA0).
                        var now = key.GetValue("DefaultSecureProtocols") is int value ? value : 0xA0;
                        key.SetValue("DefaultSecureProtocols", now | tls11And12, Microsoft.Win32.RegistryValueKind.DWord);
                    }
                }
                using (var key = Microsoft.Win32.Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Internet Settings"))
                {
                    var now = key.GetValue("SecureProtocols") is int value ? value : 0xA0;
                    key.SetValue("SecureProtocols", now | tls11And12, Microsoft.Win32.RegistryValueKind.DWord);
                }
            }
            catch (Exception e) when (e is UnauthorizedAccessException || e is System.Security.SecurityException || e is IOException)
            {
                throw new SetupException("Couldn't turn on TLS 1.2 for Windows 7: " + e.Message);
            }
        }

        /// <summary>Windows' build number (26100 is Windows 11 24H2), from the registry: Environment.OSVersion is capped at 6.2.</summary>
        public static int WindowsBuild()
        {
            using (var key = Microsoft.Win32.Registry.LocalMachine.OpenSubKey(@"SOFTWARE\Microsoft\Windows NT\CurrentVersion"))
                return int.TryParse(key?.GetValue("CurrentBuildNumber") as string, out var build) ? build : 0;
        }

        /// <summary>
        /// WLM 2009 on Windows 11 24H2 and newer: Torii's esent.dll (installer/esentfix) beside wlcomm.exe and
        /// msnmsgr.exe, without which 24H2's ESENT refuses its contact list (error 84cc0020). It hands everything on
        /// to Windows' own esent.dll.
        /// </summary>
        private void AddEsentFix(IEnumerable<string> exes)
        {
            _status("Fixing the contact list for this version of Windows…");
            byte[] dll;
            using (var stream = typeof(Setup).Assembly.GetManifestResourceStream("esent.dll"))
            using (var copy = new MemoryStream())
            {
                stream.CopyTo(copy);
                dll = copy.ToArray();
            }
            var dirs = exes.Where(e => e.EndsWith("wlcomm.exe", StringComparison.OrdinalIgnoreCase) ||
                                       (IsMessengerExe(e) && FileVersionInfo.GetVersionInfo(e).FileMajorPart == 14))
                .Select(Path.GetDirectoryName).Distinct(StringComparer.OrdinalIgnoreCase);
            foreach (var dir in dirs)
            {
                try
                {
                    File.WriteAllBytes(Path.Combine(dir, "esent.dll"), dll);
                }
                catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
                {
                    throw new SetupException("Couldn't add the contact list fix to " + dir + ": " + e.Message);
                }
            }
        }

        private async Task InstallAsync()
        {
            var work = Path.Combine(Path.GetTempPath(), "ToriiMessengerSetup");
            if (Directory.Exists(work))
                Directory.Delete(work, true);
            Directory.CreateDirectory(work);
            var installer = Path.Combine(work, Path.GetFileName(new Uri(InstallerUrl).LocalPath));

            _status("Downloading " + _choice.Name + "…");
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
            using (var web = new WebClient())
            {
                web.Headers[HttpRequestHeader.UserAgent] = "ToriiMessengerSetup/1.0";
                web.DownloadProgressChanged += (_, e) => _progress(e.ProgressPercentage * 60 / 100);
                try
                {
                    await DownloadAsync(web, InstallerUrl, installer).ConfigureAwait(false);
                }
                catch (WebException e)
                {
                    throw new SetupException("Couldn't download " + _choice.Name + ": " + e.Message);
                }
            }

            _status("Checking it's Microsoft's own installer…");
            if (!Signature.IsSignedByMicrosoft(installer))
                throw new SetupException("The downloaded installer isn't signed by Microsoft, so it wasn't run.");
            _progress(65);

            int code;
            if (_choice.Kind == Kind.Inf)
            {
                // MSN 1-4: the package installs itself from its .inf; /Q:A quiet, /R:N no restart.
                _status("Installing " + _choice.Name + "…");
                code = await RunAsync(installer, "/Q:A /R:N").ConfigureAwait(false);
            }
            else
            {
                var msi = installer;
                if (_choice.Kind == Kind.WrappedMsi)
                {
                    _status("Unpacking…");
                    var unpacked = Path.Combine(work, "unpacked");
                    Directory.CreateDirectory(unpacked);
                    await RunAsync(installer, "/T:\"" + unpacked + "\" /C /Q").ConfigureAwait(false);
                    // Messenger's own package; 8.1's also holds the Sign-in Assistant and a toolbar, which it doesn't need.
                    var found = Directory.GetFiles(unpacked, "*.msi", SearchOption.AllDirectories);
                    msi = found.FirstOrDefault(f => Path.GetFileName(f).Equals("MsnMsgs.msi", StringComparison.OrdinalIgnoreCase)) ?? found.FirstOrDefault();
                    if (msi == null)
                        throw new SetupException("Couldn't unpack " + _choice.Name + "'s installer.");
                }
                _progress(75);
                _status("Installing " + _choice.Name + "…");
                code = await RunAsync("msiexec.exe", "/i \"" + msi + "\" /qn /norestart REBOOT=ReallySuppress").ConfigureAwait(false);
            }
            // 0 done; 3010 done, wants a restart (Messenger doesn't need one).
            if (code != 0 && code != 3010)
                throw new SetupException(_choice.Name + "'s installer stopped with code " + code + ".");
            _progress(90);

            try
            {
                Directory.Delete(work, true);
            }
            catch (IOException) { /* in use; Windows cleans temp */ }
        }

        private async Task Install2009Async()
        {
            var work = Path.Combine(Path.GetTempPath(), "ToriiMessengerSetup");
            if (Directory.Exists(work))
                Directory.Delete(work, true);
            Directory.CreateDirectory(work);
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;

            // Download and check all of them first, so nothing is half installed if one is missing.
            var files = new List<(string Name, string Path)>();
            for (var i = 0; i < Wlm2009Packages.Length; i++)
            {
                var (name, url) = Wlm2009PackagesInLanguage[i];
                var file = Path.Combine(work, i + ".msi");
                _status("Downloading " + name + "…");
                var from = i * 60 / Wlm2009Packages.Length;
                using (var web = new WebClient())
                {
                    web.Headers[HttpRequestHeader.UserAgent] = "ToriiMessengerSetup/1.0";
                    web.DownloadProgressChanged += (_, e) => _progress(from + e.ProgressPercentage * 60 / Wlm2009Packages.Length / 100);
                    try
                    {
                        await DownloadAsync(web, url, file).ConfigureAwait(false);
                    }
                    catch (WebException e)
                    {
                        throw new SetupException("Couldn't download " + name + ": " + e.Message);
                    }
                }
                if (!Signature.IsSignedByMicrosoft(file))
                    throw new SetupException("The downloaded " + name + " package isn't signed by Microsoft, so nothing was installed.");
                files.Add((name, file));
            }

            for (var i = 0; i < files.Count; i++)
            {
                _status("Installing " + files[i].Name + "…");
                var code = await RunAsync("msiexec.exe", "/i \"" + files[i].Path + "\" /qn /norestart REBOOT=ReallySuppress").ConfigureAwait(false);
                // 0 done; 1638 a newer one is already installed; 3010 done, wants a restart (Messenger doesn't need one).
                if (code != 0 && code != 1638 && code != 3010)
                    throw new SetupException("The installer for " + files[i].Name + " stopped with code " + code + ".");
                _progress(60 + (i + 1) * 30 / files.Count);
            }

            try
            {
                Directory.Delete(work, true);
            }
            catch (IOException) { /* in use; Windows cleans temp */ }
        }

        /// <summary>
        /// msnmsgr.exe from another version than the Messenger installed around it (Setup 1.4 and older put an 8.5
        /// msnmsgr.exe back over a new 2009, from the .orig it kept): Windows Installer puts the right one back.
        /// </summary>
        private async Task RepairIfMixedAsync(string exe)
        {
            var resources = Path.Combine(Path.GetDirectoryName(exe), "msgsres.dll");
            if (!File.Exists(resources))
                return;
            var have = FileVersionInfo.GetVersionInfo(exe).FileMajorPart;
            var wanted = FileVersionInfo.GetVersionInfo(resources).FileMajorPart;
            if (have == wanted || wanted == 0)
                return;
            var product = FindMessengerProduct(wanted);
            if (product == null)
                throw new SetupException("Messenger's files are from two versions (" + have + " and " + wanted + "). Uninstall Windows Live Messenger (Settings, Apps), then run Setup again.");
            _status("Repairing Messenger (its program was from an older version)…");
            // Windows keeps the package without its files, so 2009 is repaired from a fresh Messenger.msi (checked like
            // any download); other versions from what Windows kept. o: put back files missing or older than the package's.
            // The package in the installed Messenger's own language: each language's is its own product, so another
            // language's can't repair it.
            var target = product;
            if (wanted == 14)
            {
                var language = InstalledLanguage(product);
                var url = language.Code == "en" ? Installers + "Messenger.msi" : Installers + "lang/wlm2009/" + language.Code + ".msi";
                var work = Path.Combine(Path.GetTempPath(), "ToriiMessengerSetup");
                Directory.CreateDirectory(work);
                var msi = Path.Combine(work, "Messenger-repair.msi");
                ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
                using (var web = new WebClient())
                {
                    web.Headers[HttpRequestHeader.UserAgent] = "ToriiMessengerSetup/1.0";
                    try
                    {
                        await DownloadAsync(web, url, msi).ConfigureAwait(false);
                    }
                    catch (WebException e)
                    {
                        throw new SetupException("Couldn't download Messenger to repair it: " + e.Message);
                    }
                }
                if (!Signature.IsSignedByMicrosoft(msi))
                    throw new SetupException("The downloaded Messenger package isn't signed by Microsoft, so nothing was changed.");
                target = "\"" + msi + "\"";
            }
            var code = await RunAsync("msiexec.exe", "/fo " + target + " /qn /norestart REBOOT=ReallySuppress").ConfigureAwait(false);
            if (code != 0 && code != 3010)
                throw new SetupException("Repairing Messenger stopped with code " + code + ". Uninstall Windows Live Messenger (Settings, Apps), then run Setup again.");
            if (FileVersionInfo.GetVersionInfo(exe).FileMajorPart != wanted)
                throw new SetupException("Messenger couldn't be repaired. Uninstall Windows Live Messenger (Settings, Apps), then run Setup again.");
        }

        /// <summary>The language an installed Messenger product is in (its Uninstall entry's Language LCID), else English.</summary>
        private static Language InstalledLanguage(string productCode)
        {
            foreach (var root in new[] { @"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall", @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall" })
            {
                using (var entry = Microsoft.Win32.Registry.LocalMachine.OpenSubKey(root + @"\" + productCode))
                {
                    if (entry?.GetValue("Language") is int lcid && lcid > 0)
                    {
                        try
                        {
                            return LanguageFor(new System.Globalization.CultureInfo(lcid), Wlm2009Languages);
                        }
                        catch (System.Globalization.CultureNotFoundException)
                        {
                            return English;
                        }
                    }
                }
            }
            return English;
        }

        /// <summary>The Windows Installer product code of the installed Windows Live Messenger of that major version.</summary>
        private static string FindMessengerProduct(int major)
        {
            foreach (var root in new[] { @"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall", @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall" })
            {
                using (var key = Microsoft.Win32.Registry.LocalMachine.OpenSubKey(root))
                {
                    if (key == null)
                        continue;
                    foreach (var name in key.GetSubKeyNames())
                    {
                        using (var entry = key.OpenSubKey(name))
                        {
                            var display = entry?.GetValue("DisplayName") as string;
                            var version = entry?.GetValue("DisplayVersion") as string;
                            if (name.StartsWith("{") && display != null && display.EndsWith("Messenger", StringComparison.OrdinalIgnoreCase)
                                && version != null && version.StartsWith(major + ".", StringComparison.Ordinal))
                                return name;
                        }
                    }
                }
            }
            return null;
        }

        /// <summary>
        /// Downloads over HTTPS, or over plain HTTP when Windows doesn't trust our certificate: Windows 7 without updates
        /// lacks Let's Encrypt's root (ISRG Root X1, 2015). Safe either way: everything downloaded is checked before it
        /// runs (Microsoft's signature).
        /// </summary>
        private static async Task DownloadAsync(WebClient web, string url, string file)
        {
            try
            {
                await web.DownloadFileTaskAsync(new Uri(url), file).ConfigureAwait(false);
            }
            catch (WebException e) when ((e.Status == WebExceptionStatus.TrustFailure || e.Status == WebExceptionStatus.SecureChannelFailure)
                                          && url.StartsWith("https://" + Server + "/", StringComparison.OrdinalIgnoreCase))
            {
                await web.DownloadFileTaskAsync(new Uri("http://" + url.Substring("https://".Length)), file).ConfigureAwait(false);
            }
        }

        private static Task<int> RunAsync(string file, string arguments) => Task.Run(() =>
        {
            using (var process = Process.Start(new ProcessStartInfo(file, arguments) { UseShellExecute = false, CreateNoWindow = true }))
            {
                process.WaitForExit();
                return process.ExitCode;
            }
        });
    }

    public sealed class SetupException : Exception
    {
        public SetupException(string message) : base(message) { }
    }
}
