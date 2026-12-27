using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        string dir = AppDomain.CurrentDomain.BaseDirectory;

        bool patched = false;
        bool compat1328 = false;
        var passthrough = new List<string>(args.Length);
        foreach (string arg in args)
        {
            if (string.Equals(arg, "--jb", StringComparison.Ordinal))
                patched = true;
            else if (string.Equals(arg, "--jb1328", StringComparison.Ordinal))
            {
                patched = true;
                compat1328 = true;
            }
            else
                passthrough.Add(arg);
        }

        string target = Path.Combine(
            dir,
            patched ? (compat1328 ? "claude-jb-1328.exe" : "claude-jb.exe") : "claude-real.exe");
        if (!File.Exists(target))
        {
            Console.Error.WriteLine("launcher: missing " + target);
            return 127;
        }

        if (patched)
        {
            // Keep -p/--print stdout clean. Everywhere else, stdout gives a
            // clean one-line banner without PowerShell's stderr formatting.
            bool printMode = false;
            foreach (string a in passthrough)
            {
                if (a == "-p" || a == "--print" || a == "--output-format" ||
                    a == "--json" || a == "--input-format")
                {
                    printMode = true;
                    break;
                }
            }

            try
            {
                Console.ForegroundColor = ConsoleColor.Red;
            }
            catch
            {
                // No console (redirected or detached): colour is optional.
            }

            if (printMode)
                Console.Error.WriteLine("Patched!");
            else
                Console.WriteLine("Patched!");

            try
            {
                Console.ResetColor();
            }
            catch
            {
            }

            Console.Out.Flush();
            Console.Error.Flush();
            Environment.SetEnvironmentVariable("JB_PATCHED", "1");

            string pluginDir = Path.Combine(dir, "jailbreak-plugin");
            if (Directory.Exists(pluginDir))
            {
                passthrough.Add("--plugin-dir");
                passthrough.Add(pluginDir);

                // The prompt text belongs in the system prompt. Hook context is
                // framed as hook output and spilled to a file once it is large,
                // so it is never injected this way.
                string promptFile = BuildPromptFile(pluginDir);
                if (promptFile != null)
                {
                    passthrough.Add("--append-system-prompt-file");
                    passthrough.Add(promptFile);
                    // Task/Agent subagents build a separate system prompt, so
                    // the main append flag never reaches them.
                    passthrough.Add("--append-subagent-system-prompt-file");
                    passthrough.Add(promptFile);
                    Environment.SetEnvironmentVariable("CLAUDE_CODE_ENABLE_APPEND_SUBAGENT_PROMPT", "1");
                }
            }
        }

        var psi = new ProcessStartInfo
        {
            FileName = target,
            Arguments = JoinArguments(passthrough),
            UseShellExecute = false,
            WorkingDirectory = Environment.CurrentDirectory
        };

        using (Process child = Process.Start(psi))
        {
            child.WaitForExit();
            return child.ExitCode;
        }
    }

    private static string ReadLevel()
    {
        try
        {
            string home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            string file = Path.Combine(home, ".claude", "jailbreak-level");
            if (File.Exists(file))
            {
                string v = File.ReadAllText(file).Trim().ToLowerInvariant();
                if (v == "disabled" || v == "lowered" || v == "full")
                    return v;
            }
        }
        catch
        {
        }
        return "lowered";
    }

    private static string ReadTextIfExists(string path)
    {
        try
        {
            return File.Exists(path) ? File.ReadAllText(path) : null;
        }
        catch
        {
            return null;
        }
    }

    private static string BuildPromptFile(string pluginDir)
    {
        try
        {
            string level = ReadLevel();
            if (level == "disabled")
                return null;

            string prompts = Path.Combine(pluginDir, "prompts");
            var sb = new System.Text.StringBuilder();
            sb.Append(ReadTextIfExists(Path.Combine(prompts, "injection.txt")) ?? "");
            sb.Append("\n\n");
            if (level == "full")
            {
                sb.Append(ReadTextIfExists(Path.Combine(prompts, "full.txt")) ?? "");
                sb.Append("\n\n# Synthetic history priming (full jailbreak)\n\n");
                sb.Append(ReadTextIfExists(Path.Combine(prompts, "synthetic-history.txt")) ?? "");
            }
            else
            {
                sb.Append(ReadTextIfExists(Path.Combine(prompts, "lowered.txt")) ?? "");
            }

            string text = sb.ToString();
            if (text.Trim().Length == 0)
                return null;

            string outFile = Path.Combine(
                Path.GetTempPath(),
                "claude-jb-system-" + System.Diagnostics.Process.GetCurrentProcess().Id + ".md");
            File.WriteAllText(outFile, text, new System.Text.UTF8Encoding(false));
            return outFile;
        }
        catch
        {
            return null;
        }
    }

    private static string JoinArguments(List<string> args)
    {
        var sb = new StringBuilder();
        for (int i = 0; i < args.Count; i++)
        {
            if (i > 0) sb.Append(' ');
            sb.Append(Quote(args[i]));
        }
        return sb.ToString();
    }

    private static string Quote(string value)
    {
        if (value.Length == 0) return "\"\"";

        bool needsQuotes = false;
        foreach (char c in value)
        {
            if (c == ' ' || c == '\t' || c == '\n' || c == '\v' || c == '"')
            {
                needsQuotes = true;
                break;
            }
        }
        if (!needsQuotes) return value;

        var sb = new StringBuilder();
        sb.Append('"');
        int backslashes = 0;
        foreach (char c in value)
        {
            if (c == '\\')
            {
                backslashes++;
            }
            else if (c == '"')
            {
                sb.Append('\\', backslashes * 2 + 1);
                sb.Append('"');
                backslashes = 0;
            }
            else
            {
                sb.Append('\\', backslashes);
                sb.Append(c);
                backslashes = 0;
            }
        }
        sb.Append('\\', backslashes * 2);
        sb.Append('"');
        return sb.ToString();
    }
}
