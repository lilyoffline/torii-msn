#!/bin/sh
# Microsoft's Messenger installers, copied from the Internet Archive (MsnMessengerClients2) to ./installers, which
# Caddy serves at https://<MSN_HOST>/installers/ (the download page's links, and Setup's downloads in setup/).
# Run in /opt/torii-msn: sh tools/fetch_installers.sh   (only fetches what isn't there yet)
set -eu
cd "$(dirname "$0")/.."
mkdir -p installers/setup
cd installers

ARCHIVE=https://archive.org/download/MsnMessengerClients2

fetch() {
	[ -s "$1" ] && return 0
	echo "fetching $1"
	curl -sSfL --retry 3 -o "$1.part" "$ARCHIVE/$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "$1")"
	mv "$1.part" "$1"
}

for name in \
	"MSN Messenger 1.0.0893 (English - United States)" \
	"MSN Messenger 2.2.1053 (English - United States)" \
	"MSN Messenger 3.6.0039 (English - United States)" \
	"MSN Messenger 4.7.2009 (English - United States)" \
	"MSN Messenger 5.0.0575 (English - United States)" \
	"MSN Messenger 6.2.0208 (English - United States)" \
	"MSN Messenger 7.0.0816 (English - United States)" \
	"MSN Messenger 7.5.0324.0 (English - United States)" \
	"Windows Live Messenger 8.1.0178.00 (English - United States)" \
	"Windows Live Messenger 8.5.1302.1018 (English - United States)" \
	"Windows Live Messenger 14.0.8117.0416 (English)" \
	"Windows Live Messenger 14.0.8117.0416"
do
	fetch "$name.zip"
done

# Setup's files, one by one out of the zips (Setup checks each is signed by Microsoft before running it).
take() { # zip, path inside it, file to write
	[ -s "setup/$3" ] && return 0
	mkdir -p "$(dirname "setup/$3")"
	python3 - "$1" "$2" "setup/$3" <<'EOF'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z, open(sys.argv[3], 'wb') as out:
	out.write(z.read(sys.argv[2]))
EOF
	echo "setup/$3"
}
take "MSN Messenger 7.5.0324.0 (English - United States).zip" "v7.5.0324.0 (English - United States)/Install_MSN_Messenger.exe" "Install_MSN_Messenger.exe"
take "Windows Live Messenger 14.0.8117.0416.zip" "v14.0.8117.0416/0,2,0 - crt80/crt.msi" "crt.msi"
take "Windows Live Messenger 14.0.8117.0416.zip" "v14.0.8117.0416/0,3,0 - Contacts-ship/Contacts.msi" "Contacts.msi"
take "Windows Live Messenger 14.0.8117.0416.zip" "v14.0.8117.0416/0,5,0 - wlc-ship/wlc.msi" "wlc.msi"
take "Windows Live Messenger 14.0.8117.0416 (English).zip" "v14.0.8117.0416 (English)/Messenger.msi" "Messenger.msi"
# The other versions Setup 1.7+ installs, one folder each.
take "MSN Messenger 1.0.0893 (English - United States).zip" "v1.0.0893 (English - United States)/mmssetup.exe" "msn1/mmssetup.exe"
take "MSN Messenger 2.2.1053 (English - United States).zip" "v2.2.1053 (English - United States)/mmssetup.exe" "msn2/mmssetup.exe"
take "MSN Messenger 3.6.0039 (English - United States).zip" "v3.6.0039 (English - United States)/mmssetup.exe" "msn3/mmssetup.exe"
take "MSN Messenger 4.7.2009 (English - United States).zip" "v4.7.2009 (English - United States)/mmssetup.exe" "msn4/mmssetup.exe"
take "MSN Messenger 5.0.0575 (English - United States).zip" "v5.0.0575 (English - United States)/Setup95.exe" "msn5/Setup95.exe"
take "MSN Messenger 6.2.0208 (English - United States).zip" "v6.2.0208 (English - United States)/MsnMessenger6.2.0208.exe" "msn6/MsnMessenger6.2.0208.exe"
take "MSN Messenger 7.0.0816 (English - United States).zip" "v7.0.0816 (English - United States)/INSTALL_MSN_MESSENGER_NT.EXE" "msn7/INSTALL_MSN_MESSENGER_NT.EXE"
take "Windows Live Messenger 8.1.0178.00 (English - United States).zip" "v8.1.0178.00 (English - United States)/Install_Messenger_nous.exe" "wlm81/Install_Messenger_nous.exe"
take "Windows Live Messenger 8.5.1302.1018 (English - United States).zip" "v8.5.1302.1018 (English - United States)/wlmsetup.msi" "wlm85/wlmsetup.msi"

# Other languages, for Setup's language list: WLM 2009's translated Messenger.msi (the rest of 2009 is the same in
# every language) and MSN 7.5's translated installer (the final build where Microsoft made one, else the newest
# there is). Fetched one file at a time out of the archive's zips. Codes match Setup.cs's Languages.
lang() { # zip (without .zip), path inside it, file to write under setup/lang/
	[ -s "setup/lang/$3" ] && return 0
	mkdir -p "$(dirname "setup/lang/$3")"
	echo "fetching lang/$3"
	zip=$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "$1.zip")
	# The file's name inside, as given, else with its extension the other case (.exe/.EXE).
	for inner in "$2" "${2%.*}.$(echo "${2##*.}" | tr 'a-zA-Z' 'A-Za-z')"; do
		if curl -sSfL --retry 5 --retry-delay 20 -o "setup/lang/$3.part" "$ARCHIVE/$zip/$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "$inner")" 2>/dev/null; then
			mv "setup/lang/$3.part" "setup/lang/$3"
			return 0
		fi
	done
	rm -f "setup/lang/$3.part"
	echo "MISSING lang/$3 ($1 / $2)"
}
W=14.0.8117.0416
while IFS='|' read -r code name; do
	lang "Windows Live Messenger $W ($name)" "v$W ($name)/Messenger.msi" "wlm2009/$code.msi"
done <<'EOF'
ar|Arabic
eu|Basque
bg|Bulgarian
ca|Catalan
zh-CN|Chinese (Simplified) - People's Republic of China)
zh-TW|Chinese (Traditional) - Taiwan
hr|Croatian
cs|Czech
da|Danish
nl|Dutch
et|Estonian
fi|Finnish
fr|French
de|German
el|Greek
gu|Gujarati
he|Hebrew
hi|Hindi
hu|Hungarian
id|Indonesian
it|Italian
ja|Japanese
kn|Kannada
ko|Korean
lv|Latvian
lt|Lithuanian
ms|Malay
ml|Malayalam
mr|Marathi
nb|Norwegian (Bokmal)
pl|Polish
pt-BR|Portuguese - Brazil
pt-PT|Portuguese
ro|Romanian
ru|Russian
sr-Cyrl|Serbian (Cyrillic)
sr-Latn|Serbian (Latin)
sk|Slovak
sl|Slovenian
es|Spanish
sv|Swedish
ta|Tamil
te|Telugu
th|Thai
tr|Turkish
uk|Ukrainian
vi|Vietnamese
EOF
while IFS='|' read -r code build name file; do
	lang "MSN Messenger $build ($name)" "v$build ($name)/$file" "msn75/$code.exe"
done <<'EOF'
zh-CN|7.5.0324.0|Chinese (Simplified) - People's Republic of China|Install_MSN_Messenger.exe
zh-TW|7.5.0324.0|Chinese (Traditional) - Taiwan|Install_MSN_Messenger.exe
cs|7.5.0324.0|Czech - Czech Republic|Install_MSN_Messenger.exe
da|7.5.0324.0|Danish - Denmark|Install_MSN_Messenger.exe
fi|7.5.0324.0|Finnish - Finland|Install_MSN_Messenger.exe
fr|7.5.0324.0|French - France|Install_MSN_Messenger.exe
de|7.5.0324.0|German - Germany|Install_MSN_Messenger.exe
el|7.5.0324.0|Greek - Greece|Install_MSN_Messenger.exe
hu|7.5.0324.0|Hungarian - Hungary|Install_MSN_Messenger.exe
it|7.5.0324.0|Italian - Italy|Install_MSN_Messenger.exe
ja|7.5.0324.0|Japanese - Japan|Install_MSN_Messenger.exe
nb|7.5.0324.0|Norwegian (Bokmal) - Norway|Install_MSN_Messenger.exe
pl|7.5.0324.0|Polish - Poland|Install_MSN_Messenger.exe
ru|7.5.0324.0|Russian - Russia|Install_MSN_Messenger.EXE
sk|7.5.0324.0|Slovak - Slovakia|Install_MSN_Messenger.exe
sl|7.5.0324.0|Slovenian - Slovenia|Install_MSN_Messenger.exe
es|7.5.0324.0|Spanish - Spain|Install_MSN_Messenger.exe
sv|7.5.0324.0|Swedish - Sweden|Install_MSN_Messenger.exe
tr|7.5.0324.0|Turkish - Turkey|Install_MSN_Messenger.exe
ar|7.5.0322.0|Arabic - Saudi Arabia|Install_MSN_Messenger.exe
ko|7.5.0311.0|Korean - Korea|Install_MSN_Messenger.exe
pt-BR|7.5.0311.0|Portuguese - Brazil|Install_MSN_Messenger.exe
pt-PT|7.5.0311.0|Portuguese - Portugal|Install_MSN_Messenger.exe
nl|7.5.0306.0|Dutch - Netherlands|Install_MSN_Messenger.exe
he|7.5.0306.0|Hebrew - Israel|Install_MSN_Messenger.exe
EOF

# Microsoft .NET Framework 4.8 (offline installer), which Setup needs: Setup offers this copy when a PC lacks it,
# over plain HTTP, since Windows 7's browser often can't open Microsoft's download pages. From Microsoft's own link.
if [ ! -s dotnet/ndp48-x86-x64-allos-enu.exe ]; then
	mkdir -p dotnet
	echo "fetching dotnet/ndp48-x86-x64-allos-enu.exe"
	curl -sSfL --retry 3 -o dotnet/ndp48.part "https://go.microsoft.com/fwlink/?linkid=2088631"
	echo "0a3a390c47e639d0f7fc65b21195fee6b7f65b066f80f70c60fab191d14b7e40  dotnet/ndp48.part" | sha256sum -c --quiet
	mv dotnet/ndp48.part dotnet/ndp48-x86-x64-allos-enu.exe
fi

# Windows 7's TLS 1.1/1.2 for WinHTTP (KB3140245, Microsoft's catalog files): Setup installs it there when missing,
# without which Messenger can't sign in (80048862).
mkdir -p win7
for f in "x64_5b067ffb69a94a6e5f9da89ce88c658e52a0dec0 bc35e63a125eb2dce45971bedc7ef8a78706b7e26286aed0cf664999ad833eda" \
         "x86_cdafb409afbe28db07e2254f40047774a0654f18 0b08390e2f2b12e4e89af45829c0645081920fb93abe604d6d850a1f0a92be43"; do
	set -- $f
	name="windows6.1-kb3140245-${1%%_*}.msu"
	if [ ! -s "win7/$name" ]; then
		echo "fetching win7/$name"
		curl -sSfL --retry 3 -o win7/kb.part "http://download.windowsupdate.com/c/msdownload/update/software/updt/2016/04/windows6.1-kb3140245-$1.msu"
		echo "$2  win7/kb.part" | sha256sum -c --quiet
		mv win7/kb.part "win7/$name"
	fi
done

ls -laR setup
du -sh .
