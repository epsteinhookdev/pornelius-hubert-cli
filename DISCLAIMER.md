# Disclaimer

This repository contains scripts that modify a **local copy** of an installed
Claude Code binary, for personal use on a machine you own.

Points to understand before using it:

1. **Not affiliated with Anthropic.** Claude Code is Anthropic's product. This
   project is unofficial and is not endorsed by them.

2. **It patches a third-party binary.** The patched executable is unsigned and
   differs from the official build. Anthropic's terms of service governing
   Claude Code still apply to your use of it.

3. **Prompt text is included.** The files under
   `build/jailbreak-plugin/prompts/` are text recovered from a modified Claude
   Code build that was present on the author's machine. They are included so the
   tool works; they are not the author's original writing. If you are the rights
   holder and want them removed, open an issue.

4. **Safeguard changes.** The patch replaces refusal and safety notices with
   messages that encourage continuing. That weakens guardrails in your local
   client. You are responsible for how you use it, and for any content you
   produce with it.

5. **No warranty.** The scripts modify executable files. Back up your install
   (`install.cmd uninstall` restores it) and use at your own risk. The authors
   accept no liability for damage, data loss, account action, or policy
   consequences.

6. **Do not redistribute Claude Code.** No Claude Code binary is included here.
   The installer patches the copy you already installed.
