8PM MARIO KART WII - v0.1.0 PORTABLE CANDIDATE
Windows 64-bit / WiiCompiled only

This is an installation-focused fork of therenow9's MKWii 8P Splitscreen
v1.2.1 (GPLv3). The eight-player gameplay code and WiiCompiled 0.9.4
payload are unchanged. No game disc, save or extracted game assets ship here.

INSTALL
1. Extract this archive to a temporary/download folder. Keep payload beside setup.
2. Run 8PM Mario Kart Wii Setup.exe. Choose a new empty install folder
   or the same 8PM folder for updates.
3. Choose your own supported Mario Kart Wii disc (RMCE01, RMCP01, RMCJ01).
   Select the original-game edition; optionally select the Retro Rewind
   edition with your existing local RetroRewind6 version 6.13.5.
4. Setup builds the native game locally. Allow around 28 GiB free plus
   your disc and approximately 5 GiB extra for Retro Rewind. More space
   is needed for retaining previous versions.
5. Run 8PM Mario Kart Wii.exe inside the installed folder. If both editions
   are installed, choose which to play. For a frontend, pass --edition mkw
   or --edition rr. No Dolphin or real Wii is needed.

PORTABILITY
Close the game and setup before moving the entire install folder.
All local assets, compilation tools, disc input, user data, and saves stay
inside it. The top-level executable locates its files relative to itself.
A free virtual drive letter is used only while building or playing to
reduce toolchain path depth, without changing Windows long-path settings.
Use a writable local Windows drive. A truly overlong destination root,
UNC/network filesystem, an unsupported component, or no available drive
letter can still prevent SUBST. A force-killed process may leave a mapping
until reboot. Move only the full folder, not just the launcher.

UPDATE
Use the new setup and select the existing folder. Leave disc blank to
reuse the stored local disc. Same version and payload skip recompilation.
A changed version rebuilds in a fresh staging directory, copies previous
UserData, controller configs and redirected saves, and publishes only on
success. Previous editions are retained in old-* folders as rollback
copies; remove them only after confirming the updated game works.
If a stage fails, its s-* directory is left for diagnostics, not used by
launch. Do not delete a previous edition until you are satisfied.

This candidate has automated path and packaging checks but still needs
a complete install and gameplay/relocation test using your own disc.
No copyrighted game assets are included or downloaded.

Credits / GPLv3:
https://github.com/therenow9/mkwii-8p-splitscreen
https://github.com/therenow9/Wiicompiled
https://github.com/Retro-Rewind-Team/rr-pulsar
See SOURCE.txt and LICENSES for corresponding source and notices.
