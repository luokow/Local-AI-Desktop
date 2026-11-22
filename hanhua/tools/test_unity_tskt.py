import struct
import unittest
import unity_tskt

def s(value):
    raw = value.encode('utf-8'); return struct.pack('<i', len(raw)) + raw + bytes((-len(raw)) % 4)
def fixture(rows):
    header = b'\0' * 28 + s('fixture')
    body = struct.pack('<i', len(rows))
    for command, values in rows:
        body += struct.pack('<ii', command, len(values)) + b''.join(s(v) for v in values)
    return header + body

class TsktTests(unittest.TestCase):
    def test_strict_parser_retains_talk_segments_and_rejects_trailing_bytes(self):
        raw = fixture([(8, ['text', '始める']), (0, ['text', '\n続き']), (1, ['file', 'bg'])])
        rows = unity_tskt.parse_storyscript_asset_raw(raw)
        self.assertEqual([(r['command'], r['parameters']) for r in rows[:2]], [('talk', ['text', '始める']), ('talkAppend', ['text', '\n続き'])])
        with self.assertRaises(ValueError): unity_tskt.parse_storyscript_asset_raw(raw + b'\0')

    def test_ruby_readings_only_accept_tskt_japanese_ruby_syntax(self):
        text = '「{根津:ねづ}先輩と{松代:まつしろ}へ」'
        self.assertEqual(unity_tskt.japanese_ruby_readings(text), {'ねづ', 'まつしろ'})
        self.assertEqual(unity_tskt.japanese_ruby_readings('{var:format}'), set())
