# Kite on Windows

The same Kite: the same window, models, settings, add-ons and address for apps.
It needs Windows 11 and an NVIDIA card with a recent driver.

**Not tried on a PC with an NVIDIA card yet.** What GitHub's Windows machines can
check without one is checked there, on every change: see the Actions page.

## Installing

1. On GitHub press **Code**, then **Download ZIP**, and unpack all of it.
2. Open **Install Kite** in the `windows` folder. Windows may warn about a file
   from the internet; choose **More info**, then **Run anyway**.

No administrator is needed. It gets a Python of its own and Qt, checks both, and
puts Kite in the Start menu. Kite runs while its window is open, and nothing of it
after that. To update, press **Check for updates** and then **Update** in
Settings: Kite closes, its installer shows what it does, and Kite opens again. To remove it, use **Installed apps** in Windows' settings;
models and settings stay.

In a new terminal the `kite` command works as in the main README. `kite stop`
ends what runs without a window, or after a crash.

## What is different

- **The programs aren't locked in.** That is a feature of Kite on Linux. Kite
  itself stores and logs nothing you say to a model on Windows either, but Windows
  may write parts of a chat to its page file, and nothing stops an engine from
  using the internet or the disk.
- **Language models only.** Pictures, music and speech to text are only for Linux so far.
- **Dory 2.0** needs its engine built on the PC, and for that Microsoft's C++ Build
  Tools and NVIDIA's CUDA Toolkit, both large. When they are missing, Kite says
  what to type to get them. The other models need neither.
- **Other devices:** when you turn that on, Windows asks whether Kite may change
  its firewall. It adds one rule, for private networks only.
- **Memory:** what Kite uses of normal memory is counted as Windows counts it, with
  the parts of a model's file that are in memory.
- Add-ons go in `%APPDATA%\Kite\addons`. Those written for Linux work, if they
  use a release of llama.cpp or a fork of it on GitHub.

## How it is made

Nothing in Kite's own folders knows about Windows. `kite_windows` puts Windows'
parts in the places of Linux' ones before Kite starts; see `put_in_place()`.

`tests\run.py` runs Kite's own tests that way, and then those for the parts.
`tests/on-linux` does it with Wine, on Linux. On GitHub's Windows machines
`tests\on_github.py` also installs Kite, chats with a small model and builds
Dory's engine.
