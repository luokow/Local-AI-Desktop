using System.Text;
using QwenLocalChat.Core;

internal static class GlossaryFileIntegrityTests
{
    public static void Run()
    {
        var root = Directory.CreateTempSubdirectory("glossary-import-");
        try
        {
            string Read(string name, byte[] bytes)
            {
                var path = Path.Combine(root.FullName, name);
                File.WriteAllBytes(path, bytes);
                try { return HanhuaGlossary.ImportFileAsync(path).GetAwaiter().GetResult(); }
                finally
                {
                    if (!File.ReadAllBytes(path).AsSpan().SequenceEqual(bytes))
                        throw new InvalidOperationException($"Import changed the source file {name}.");
                }
            }

            void Reject<T>(string name, byte[] bytes) where T : Exception
            {
                try { Read(name, bytes); }
                catch (T) { return; }
                throw new InvalidOperationException($"{name} was accepted instead of raising {typeof(T).Name}.");
            }

            void Expect(string name, byte[] bytes, string expected)
            {
                var actual = Read(name, bytes);
                if (actual != expected)
                    throw new InvalidOperationException($"{name}: expected [{expected}], received [{actual}].");
            }

            // The CSV still has two columns if a forgiving reader substitutes U+FFFD.
            Reject<DecoderFallbackException>("invalid.csv", [0x41, 0x2C, 0xC3, 0x28, 0x0D, 0x0A]);
            Reject<DecoderFallbackException>("truncated-utf8.txt", [0xEF, 0xBB, 0xBF, 0x41, 0x3D, 0xF0, 0x9F]);
            Reject<DecoderFallbackException>("odd-utf16le.txt", [0xFF, 0xFE, 0x41, 0, 0x42]);
            Reject<DecoderFallbackException>("surrogate-utf16be.txt", [0xFE, 0xFF, 0xD8, 0]);
            Reject<DecoderFallbackException>("surrogate-utf32le.txt", [0xFF, 0xFE, 0, 0, 0, 0xD8, 0, 0]);
            Reject<DecoderFallbackException>("truncated-utf32be.txt", [0, 0, 0xFE, 0xFF, 0, 0, 0x41]);

            Reject<InvalidDataException>("nul.txt", "A=B\0C"u8.ToArray());
            Reject<InvalidDataException>("nul.csv", "A,B\r\nC,D\0E"u8.ToArray());
            Reject<InvalidDataException>("nul-source.json", """{"A\u0000B":"C"}"""u8.ToArray());
            Reject<InvalidDataException>("nul-target.json", """{"A":"B\u0000C"}"""u8.ToArray());
            Reject<FormatException>("surrogate-source.json", """{"\uD800":"C"}"""u8.ToArray());
            Reject<FormatException>("surrogate-target.json", """{"A":"B","\u98A8":"\uDC00"}"""u8.ToArray());
            Reject<FormatException>("third-column.csv", "A,B\r\nC,D,E"u8.ToArray());
            Reject<FormatException>("multiline.csv", "A,\"B\r\nC\""u8.ToArray());
            Reject<FormatException>("missing-translation.json", """{"A":null}"""u8.ToArray());

            const string csv = "\"風鈴, \"\"羽\"\"🪶\",\"风铃, \"\"羽\"\"🪶\"\r\n"
                + "\\C[1]{0},\\C[1]{0}\r\n風鈴,风铃\r\n風鈴,铃声\r\n符号,\uFFFD\r\n";
            const string rows = "風鈴, \"羽\"🪶 = 风铃, \"羽\"🪶\n"
                + "\\C[1]{0} = \\C[1]{0}\n風鈴 = 风铃\n風鈴 = 铃声\n符号 = \uFFFD";
            Expect("plain.CSV", Encoding.UTF8.GetBytes(csv), rows);
            foreach (var encoding in new Encoding[] { Encoding.UTF8, Encoding.Unicode, Encoding.BigEndianUnicode,
                         Encoding.UTF32, new UTF32Encoding(bigEndian: true, byteOrderMark: true) })
                Expect($"bom-{encoding.CodePage}.csv", [.. encoding.GetPreamble(), .. encoding.GetBytes(csv)], rows);

            const string notes = "# 备注\r\n　風鈴 = 风铃🪶\r\n    原样保留 \\0 和 \\u0000\r\n";
            Expect("notes.txt", Encoding.UTF8.GetBytes(notes), notes);
            Expect("literal.json", """{"風鈴":"风铃🪶","符号":"\uFFFD","制御":"\\C[1]{0}"}"""u8.ToArray(),
                "風鈴 = 风铃🪶\n符号 = \uFFFD\n制御 = \\C[1]{0}");
            Expect("paired.json", """{"\uD83E\uDEB6":"\uD83E\uDEB6","\\uD800":"\\u0000"}"""u8.ToArray(),
                "🪶 = 🪶\n\\uD800 = \\u0000");
        }
        finally { root.Delete(recursive: true); }
    }
}
