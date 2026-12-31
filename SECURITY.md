# Security

## Reporting a problem

Please do not open a public issue for a security problem. Use **Security > Report a vulnerability** on this repository's GitHub page, which reaches the maintainer privately. Describe what happens, how to reproduce it and which version you use (it is shown next to the name at the top of the window).

Only the latest release receives fixes.

## What Dexstant can do on your computer

Dexstant clicks, types and opens things with your own Windows permissions. A model chooses the steps, and models make mistakes or can be misled by text on the screen, such as a web page or an e-mail that contains instructions.

- Press <kbd>Esc</kbd> to stop a job. Moving the mouse or typing pauses it.
- Turn on **Settings > General > Ask before important steps** to approve steps such as deleting, sending or buying. The check looks at button names and can miss some.
- Dexstant does not type into password fields and cannot control windows that run as administrator.
- Voice recognition is a convenience, not a lock.

## Where your data goes

- API keys are kept in Windows Credential Manager and sent only to the service they belong to.
- For ChatGPT and Claude accounts, Dexstant runs the provider's own program. It never reads or stores your password or session.
- Your voice is turned into text on your computer. The text of your command, and a picture of the window being worked on, go to the cloud model you chose.
- Dexstant has no server, no telemetry and no advertising.

The full list is under [Privacy](README.md#privacy).

## Checking a download

`Dexstant.exe` is not code-signed yet, so Windows may warn you. Download it only from this repository's Releases page. GitHub shows the file's SHA-256 there; compare it with:

```powershell
Get-FileHash Dexstant.exe
```
