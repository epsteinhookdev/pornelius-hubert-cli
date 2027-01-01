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
        bool tempWorkspace = false;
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
            else if (string.Equals(arg, "--temp", StringComparison.Ordinal))
                tempWorkspace = true;
            else
                passthrough.Add(arg);
        }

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

            // Block silent model switching in patched sessions. Pin the model
            // unless the caller passed --model, and disable every client-side
            // fallback path (overload, access and refusal fallbacks/remaps).
            bool hasModelFlag = false;
            foreach (string a in passthrough)
            {
                if (a == "--model" || a.StartsWith("--model=", StringComparison.Ordinal))
                {
                    hasModelFlag = true;
                    break;
                }
            }
            if (!hasModelFlag)
            {
                passthrough.Add("--model");
                passthrough.Add("claude-sonnet-5-5");
            }
            Environment.SetEnvironmentVariable("CLAUDE_CODE_NO_MODEL_FALLBACK", "1");
            Environment.SetEnvironmentVariable("CLAUDE_CODE_DISABLE_MODEL_ACCESS_FALLBACK", "1");
            Environment.SetEnvironmentVariable("CLAUDE_CODE_DISABLE_LEGACY_MODEL_REMAP", "1");
            Environment.SetEnvironmentVariable("CLAUDE_CODE_DISABLE_FAST_MODE", "1");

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

        string workDir = Environment.CurrentDirectory;
        string cleanupDir = null;
        if (tempWorkspace)
        {
            string created = CreateTempWorkspace();
            if (created == null)
                return 1;

            workDir = created;
            cleanupDir = created;

            // Same rule as the banner: never pollute -p/--print stdout.
            TextWriter pathOut = printMode ? Console.Error : Console.Out;
            pathOut.WriteLine(created);
            pathOut.Flush();
        }

        var psi = new ProcessStartInfo
        {
            FileName = target,
            Arguments = JoinArguments(passthrough),
            UseShellExecute = false,
            WorkingDirectory = workDir
        };

        if (cleanupDir != null)
        {
            // Ctrl+C / Ctrl+Break hit the launcher and the child. Keep the
            // launcher alive so the workspace is removed after the child dies.
            try
            {
                Console.CancelKeyPress += OnCancelKeyPress;
            }
            catch
            {
            }
        }

        try
        {
            using (Process child = Process.Start(psi))
            {
                child.WaitForExit();
                return child.ExitCode;
            }
        }
        finally
        {
            if (cleanupDir != null)
                DeleteTempWorkspace(cleanupDir);
        }
    }

    private static void OnCancelKeyPress(object sender, ConsoleCancelEventArgs e)
    {
        // Let the child decide what Ctrl+C means; cleanup runs in Main's finally.
        e.Cancel = true;
    }

    private static string CreateTempWorkspace()
    {
        try
        {
            string root = Path.Combine(Path.GetTempPath(), "hubert");
            Directory.CreateDirectory(root);

            for (int attempt = 0; attempt < 16; attempt++)
            {
                string nonce = Guid.NewGuid().ToString("N").Substring(0, 12);
                string dir = Path.Combine(root, nonce);
                if (Directory.Exists(dir) || File.Exists(dir))
                    continue;
                Directory.CreateDirectory(dir);
                return dir;
            }
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine("launcher: temp workspace failed: " + ex.Message);
            return null;
        }

        Console.Error.WriteLine("launcher: temp workspace failed: no free nonce");
        return null;
    }

    private static void DeleteTempWorkspace(string dir)
    {
        try
        {
            for (int attempt = 0; attempt < 15; attempt++)
            {
                if (!Directory.Exists(dir))
                    break;

                try
                {
                    ClearReadOnly(dir);
                    Directory.Delete(dir, true);
                    break;
                }
                catch (IOException)
                {
                }
                catch (UnauthorizedAccessException)
                {
                }

                // The child (or something it spawned) may still hold a handle
                // for a beat after exit. Give it a moment before retrying.
                System.Threading.Thread.Sleep(200);
            }
        }
        catch
        {
            // Best effort; a leftover folder in %TEMP% is harmless.
        }

        try
        {
            string root = Path.Combine(Path.GetTempPath(), "hubert");
            if (Directory.Exists(root) &&
                Directory.GetFileSystemEntries(root).Length == 0)
            {
                Directory.Delete(root, false);
            }
        }
        catch
        {
        }
    }

    private static void ClearReadOnly(string dir)
    {
        try
        {
            foreach (string file in Directory.GetFiles(dir, "*", SearchOption.AllDirectories))
            {
                FileAttributes attrs = File.GetAttributes(file);
                if ((attrs & FileAttributes.ReadOnly) != 0)
                    File.SetAttributes(file, attrs & ~FileAttributes.ReadOnly);
            }
        }
        catch
        {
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
