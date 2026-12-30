// Private loopback stand-in for the text, translation and video services. No inference.
using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;

internal static class ModelFixture
{
    private static int Main(string[] args)
    {
        string root = Environment.GetEnvironmentVariable("LOCAL_AI_FRAME_TEST");
        if (String.IsNullOrEmpty(root)) return 2;
        string marker = Path.Combine(root, "enable-model-fixture");
        if (!File.Exists(marker)) return 2;
        int portIndex = Array.IndexOf(args, "--port");
        int aliasIndex = Array.IndexOf(args, "--alias");
        if (portIndex < 0 || portIndex + 1 >= args.Length) return 2;
        int port = Int32.Parse(args[portIndex + 1]);
        string alias = aliasIndex >= 0 ? args[aliasIndex + 1] : "comfy";
        var listener = new TcpListener(IPAddress.Loopback, port);
        listener.Start();
        int pid = Process.GetCurrentProcess().Id;
        File.WriteAllText(Path.Combine(root, "listener-" + port + ".pid"), pid.ToString());
        string stop = Path.Combine(root, "exit-fixture-" + pid);
        var deadline = DateTime.UtcNow.AddMinutes(3);
        try
        {
            while (File.Exists(marker) && !File.Exists(stop) && DateTime.UtcNow < deadline)
            {
                if (!listener.Pending()) { Thread.Sleep(20); continue; }
                using (var client = listener.AcceptTcpClient())
                {
                    client.ReceiveTimeout = 1500;
                    try { Respond(client, alias, root, args); } catch (IOException) { }
                }
            }
        }
        finally { listener.Stop(); }
        return 0;
    }

    private static string JsonString(string value)
    {
        return "\"" + value.Replace("\\", "\\\\").Replace("\"", "\\\"") + "\"";
    }

    private static void Respond(TcpClient client, string alias, string root, string[] args)
    {
        var stream = client.GetStream();
        var reader = new StreamReader(stream, Encoding.ASCII, false);
        var request = reader.ReadLine();
        if (String.IsNullOrEmpty(request)) return;
        string path = request.Split(' ')[1];
        int contentLength = 0;
        bool chunked = false;
        string line;
        while (!String.IsNullOrEmpty(line = reader.ReadLine()))
        {
            if (line.StartsWith("Content-Length:", StringComparison.OrdinalIgnoreCase))
                contentLength = Int32.Parse(line.Substring(15).Trim(), CultureInfo.InvariantCulture);
            if (line.StartsWith("Transfer-Encoding:", StringComparison.OrdinalIgnoreCase))
                chunked = line.IndexOf("chunked", StringComparison.OrdinalIgnoreCase) >= 0;
        }
        string body;
        if (chunked)
        {
            var joined = new StringBuilder();
            int count;
            while ((count = Int32.Parse(reader.ReadLine().Split(';')[0], NumberStyles.HexNumber)) > 0)
            {
                joined.Append(Drain(reader, count));
                reader.ReadLine();
            }
            reader.ReadLine();
            body = joined.ToString();
        }
        else body = Drain(reader, contentLength);
        // Opt-in only. A small simulated window makes the ordinary conversation
        // path observable without loading a model or recording any message text.
        var windowPath = Path.Combine(root, "chat-test-window");
        bool trace = File.Exists(windowPath);
        if (trace)
            File.AppendAllText(Path.Combine(root, "chat-service-requests.txt"), path + Environment.NewLine);
        string json = "{}";
        if (path == "/v1/models")
        {
            // The private WinUI probe holds this reply to make the product's
            // intermediate model-start presentation observable.
            var delay = Path.Combine(root, "delay-model-health");
            var stop = Path.Combine(root, "exit-fixture-" + Process.GetCurrentProcess().Id);
            while (File.Exists(delay) && !File.Exists(stop)) Thread.Sleep(10);
            if (File.Exists(stop)) return;
            json = "{\"data\":[{\"id\":\"" + alias + "\"}]}";
        }
        else if (path == "/system_stats")
            json = "{\"system\":{\"argv\":[" + String.Join(",", Array.ConvertAll(args, JsonString)) + "]}}";
        else if (path == "/health") json = "{\"status\":\"ok\"}";
        else if (path == "/props")
        {
            var size = trace ? Int32.Parse(File.ReadAllText(windowPath), CultureInfo.InvariantCulture) : 8192;
            json = "{\"default_generation_settings\":{\"n_ctx\":" + size + "}}";
        }
        else if (path == "/free") File.WriteAllText(Path.Combine(root, "video-free-request"), body);
        else if (path == "/slots") json = File.Exists(Path.Combine(root, "private-text-job"))
            ? "[{\"is_processing\":true}]" : "[]";
        else if (trace && (path == "/apply-template" || path == "/v1/chat/completions/input_tokens"))
        {
            var messages = System.Text.RegularExpressions.Regex.Matches(body, "\"role\"\\s*:").Count;
            var costPath = Path.Combine(root, "chat-test-pair-cost");
            var pairCost = File.Exists(costPath) ? Int32.Parse(File.ReadAllText(costPath), CultureInfo.InvariantCulture) : 500;
            // Zero selects a content-sensitive fixture for unequal length replies.
            var units = pairCost == 0 ? body.Length : 32 + (messages - 1) / 2 * pairCost;
            json = path == "/apply-template" ? "{\"prompt\":\"units-" + units + "\"}"
                : "{\"input_tokens\":" + units + "}";
        }
        else if (trace && path == "/tokenize")
        {
            var units = System.Text.RegularExpressions.Regex.Match(body, "units-(\\d+)").Groups[1].Value;
            var count = Int32.Parse(units, CultureInfo.InvariantCulture);
            if (count < 1 || count > 100000) throw new InvalidDataException();
            json = "{\"tokens\":[1" + new StringBuilder().Insert(0, ",1", count - 1) + "]}";
        }
        else if (path == "/apply-template") json = "{\"prompt\":\"fixture\"}";
        else if (path == "/tokenize") json = "{\"tokens\":[1,2]}";
        else if (path == "/v1/chat/completions")
        {
            File.WriteAllText(Path.Combine(root, "chat-request-received"), "");
            File.WriteAllText(Path.Combine(root, "chat-request-body.json"), body);
            if (File.Exists(Path.Combine(root, "enable-stream-reading")))
            {
                WriteReadingStream(stream, root);
                return;
            }
            var deadline = DateTime.UtcNow.AddSeconds(12);
            while (DateTime.UtcNow < deadline && !File.Exists(Path.Combine(root, "reply-to-chat")))
                Thread.Sleep(25);
            json = "{\"choices\":[{\"message\":{\"role\":\"assistant\",\"content\":\"private-window-ok\"},\"finish_reason\":\"stop\"}]}";
            var answer = Path.Combine(root, "private-advice-response.json");
            if (File.Exists(answer)) json = File.ReadAllText(answer, Encoding.UTF8);
        }
        else if (path.StartsWith("/object_info/")) json = "{\"" + Uri.UnescapeDataString(path.Substring(13)) + "\":{}}";
        else if (path == "/queue") json = File.Exists(Path.Combine(root, "private-video-job"))
            ? "{\"queue_running\":[[1,\"private-video-job\"]],\"queue_pending\":[]}"
            : "{\"queue_running\":[],\"queue_pending\":[]}";
        byte[] responseBody = Encoding.UTF8.GetBytes(json);
        byte[] header = Encoding.ASCII.GetBytes("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " + responseBody.Length + "\r\nConnection: close\r\n\r\n");
        stream.Write(header, 0, header.Length);
        stream.Write(responseBody, 0, responseBody.Length);
    }

    private static void WriteReadingStream(Stream stream, string root)
    {
        using (var writer = new StreamWriter(stream, new UTF8Encoding(false)) { AutoFlush = true, NewLine = "\r\n" })
        {
            writer.WriteLine("HTTP/1.1 200 OK");
            writer.WriteLine("Content-Type: text/event-stream");
            writer.WriteLine("Connection: close");
            writer.WriteLine();
            int parts = File.Exists(Path.Combine(root, "one-stream-fragment")) ? 1 : 160;
            for (int index = 1; index <= parts; index++)
            {
                string segment = "第 " + index.ToString("D3") + " 段流式内容。";
                writer.WriteLine("data: {\"choices\":[{\"delta\":{\"content\":\"" + segment + "\\n\"}}]}");
                writer.WriteLine();
                Thread.Sleep(10);
            }
            File.WriteAllText(Path.Combine(root, "stream-awaiting-finish"), "");
            var deadline = DateTime.UtcNow.AddSeconds(30);
            while (!File.Exists(Path.Combine(root, "stream-continue")) && DateTime.UtcNow < deadline)
                Thread.Sleep(25);
            writer.WriteLine("data: {\"choices\":[{\"delta\":{\"content\":\"最终一段。\"},\"finish_reason\":\"stop\"}]}");
            writer.WriteLine();
            writer.WriteLine("data: [DONE]");
            writer.WriteLine();
        }
    }

    private static string Drain(StreamReader reader, int count)
    {
        var result = new StringBuilder();
        var buffer = new char[4096];
        while (count > 0)
        {
            int n = reader.Read(buffer, 0, Math.Min(buffer.Length, count));
            if (n == 0) throw new EndOfStreamException();
            result.Append(buffer, 0, n);
            count -= n;
        }
        return result.ToString();
    }
}
