using System;
using System.IO;
using System.Reflection;
using System.Text;

namespace ToriiMessengerSetup
{
    /// <summary>
    /// What patcher/patch-msn.ps1 does (Escargot's msn-patcher peimp.py): adds an import of escargot.dll!ImportMe to
    /// the Messenger exe, in a new ".scrgt" section holding a copy of the import table plus the new entry, so Windows
    /// loads the switcher with Messenger; puts escargot.dll next to it, and the ini naming the server.
    /// </summary>
    public static class Patcher
    {
        public const string SectionName = ".scrgt";

        /// <summary>Patches <paramref name="exe"/> (keeping the original as .orig) to use <paramref name="server"/>.</summary>
        public static void Patch(string exe, string server)
        {
            var dir = Path.GetDirectoryName(exe);
            var orig = exe + ".orig";
            var current = File.ReadAllBytes(exe);
            byte[] source;
            if (!HasSection(current, SectionName))
            {
                // Not patched: a Messenger freshly installed (or updated) here. It is the original now, whatever an
                // older .orig says (an 8.5 one left there made Setup put 8.5 back over a new 2009).
                File.Copy(exe, orig, true);
                source = current;
            }
            else if (File.Exists(orig) && SameVersion(orig, exe))
                // Patched before: again from the original, so a new server or switcher takes.
                source = File.ReadAllBytes(orig);
            else
                // Patched, without its original: leave the program as it is, refresh the switcher and its settings.
                source = null;
            // Every Messenger loads the switcher (escargot.dll), which points it at our server.
            if (source != null)
                File.WriteAllBytes(exe, AddImport(source, "escargot.dll", "ImportMe"));

            using (var dll = Assembly.GetExecutingAssembly().GetManifestResourceStream("escargot.dll"))
            using (var file = File.Create(Path.Combine(dir, "escargot.dll")))
                dll.CopyTo(file);

            // configserver: where Messenger's config comes from (the switcher's default is Escargot's own site).
            File.WriteAllText(exe + "-escargot.ini", "[options]\r\ntype=msn\r\nserver=" + server + "\r\nconfigserver=" + server + "\r\n", Encoding.ASCII);
        }

        private static bool SameVersion(string a, string b) =>
            System.Diagnostics.FileVersionInfo.GetVersionInfo(a).FileVersion == System.Diagnostics.FileVersionInfo.GetVersionInfo(b).FileVersion;

        public static bool IsPatched(string exe)
        {
            try
            {
                return HasSection(File.ReadAllBytes(exe), SectionName);
            }
            catch (IOException)
            {
                return false;
            }
        }

        public static bool HasSection(byte[] data, string name)
        {
            var pe = (int)U32(data, 0x3C);
            var numSec = U16(data, pe + 6);
            var table = pe + 0x78 + 16 * 8;
            for (var i = 0; i < numSec; i++)
            {
                if (Encoding.ASCII.GetString(data, table + 40 * i, 8).TrimEnd('\0') == name)
                    return true;
            }
            return false;
        }

        public static byte[] AddImport(byte[] data, string dllName, string funcName)
        {
            if (data.Length < 0x40 || data[0] != 0x4D || data[1] != 0x5A)
                throw new InvalidDataException("Not an exe (no MZ header).");
            var pe = (int)U32(data, 0x3C);
            if (U32(data, pe) != 0x00004550)
                throw new InvalidDataException("No PE header.");
            if (U16(data, pe + 4) != 0x014C)
                throw new InvalidDataException("Not a 32-bit exe.");
            var numSec = U16(data, pe + 6);
            var secAlign = (int)U32(data, pe + 0x38);
            var sizeImg = U32(data, pe + 0x50);
            if (U32(data, pe + 0x4C) != 0 || U32(data, pe + 0x70) != 0)
                throw new InvalidDataException("Unexpected optional header.");

            var dirs = pe + 0x78;
            var rvaImp = (int)U32(data, dirs + 8);
            var sizImp = (int)U32(data, dirs + 12);

            var secTable = dirs + 16 * 8;
            int firstRaw = int.MaxValue, maxVirt = 0, baseImp = -1;
            for (var i = 0; i < numSec; i++)
            {
                var s = secTable + 40 * i;
                if (Encoding.ASCII.GetString(data, s, 8).TrimEnd('\0') == SectionName)
                    throw new InvalidOperationException("This exe is already patched.");
                int vsize = (int)U32(data, s + 8), vaddr = (int)U32(data, s + 12);
                int rsize = (int)U32(data, s + 16), raddr = (int)U32(data, s + 20);
                maxVirt = Math.Max(maxVirt, vsize + vaddr);
                firstRaw = Math.Min(firstRaw, raddr);
                if (vaddr <= rvaImp && rvaImp < vaddr + rsize)
                    baseImp = raddr + (rvaImp - vaddr);
            }
            if (baseImp < 0)
                throw new InvalidDataException("Import table not found.");

            var free = secTable + 40 * numSec;
            if (firstRaw - free < 100)
                throw new InvalidDataException("No room for another section header.");
            for (var i = free; i < firstRaw; i++)
            {
                if (data[i] != 0)
                    throw new InvalidDataException("Header gap is not empty.");
            }

            maxVirt += (secAlign - maxVirt % secAlign) % secAlign;
            var padLen = (secAlign - data.Length % secAlign) % secAlign;
            var newRaw = data.Length + padLen;

            var nameBytes = Encoding.ASCII.GetBytes(dllName);
            var funcBytes = Encoding.ASCII.GetBytes(funcName);
            var nameRva = (uint)(maxVirt + sizImp + 20);         // right after the new table
            var thunks = nameRva + (uint)nameBytes.Length + 1;   // lookup table; the IAT 8 bytes on
            var hint = thunks + 16;                              // hint/name entry

            var sect = new byte[0x1000];
            // The old descriptors without their null terminator, the new one, then a new terminator.
            Array.Copy(data, baseImp, sect, 0, sizImp - 20);
            var d = sizImp - 20;
            Put(sect, d, thunks);
            Put(sect, d + 12, nameRva);
            Put(sect, d + 16, thunks + 8);
            var o = sizImp + 20;
            Array.Copy(nameBytes, 0, sect, o, nameBytes.Length);
            o += nameBytes.Length + 1;
            Put(sect, o, hint);
            o += 8;
            Put(sect, o, hint);
            o += 8 + 2;
            Array.Copy(funcBytes, 0, sect, o, funcBytes.Length);
            o += funcBytes.Length + 1;
            if (o > 0x1000)
                throw new InvalidDataException("Import table too big.");

            var output = new byte[newRaw + 0x1000];
            Array.Copy(data, output, data.Length);
            PutU16(output, pe + 6, (ushort)(numSec + 1));
            Put(output, dirs + 8, (uint)maxVirt);
            Put(output, dirs + 12, (uint)(sizImp + 20));
            Put(output, pe + 0x50, sizeImg + 0x1000);
            Array.Copy(Encoding.ASCII.GetBytes(SectionName), 0, output, free, SectionName.Length);
            Put(output, free + 8, 0x1000);
            Put(output, free + 12, (uint)maxVirt);
            Put(output, free + 16, 0x1000);
            Put(output, free + 20, (uint)newRaw);
            Put(output, free + 36, 0xC0000040);   // data, readable, writable
            Array.Copy(sect, 0, output, newRaw, 0x1000);
            return output;
        }

        private static uint U32(byte[] b, int o) => BitConverter.ToUInt32(b, o);
        private static ushort U16(byte[] b, int o) => BitConverter.ToUInt16(b, o);
        private static void Put(byte[] b, int o, uint v) => Array.Copy(BitConverter.GetBytes(v), 0, b, o, 4);
        private static void PutU16(byte[] b, int o, ushort v) => Array.Copy(BitConverter.GetBytes(v), 0, b, o, 2);
    }
}
