# Windows startup

Use Python 3.13.4 or newer for canonical path resolution. Cycle 1 ran on Windows with Python 3.13.14 and Node 26.14.0.

From the isolated `rf-product-recovery-001` directory, use this command.

```powershell
python -B app.py
```

Open [http://127.0.0.1:8126](http://127.0.0.1:8126). On the first run, enter the setup token shown in the local console and choose an owner password of at least eight characters. Submit setup, then sign in with that password. Reloading an authenticated page restores its CSRF token. Use the sign-out control to end the session. Press Ctrl+C in the launch console to stop the server. Restart with the same command and directory to reuse the local database and owner account.

The default SQLite file is `relayforge_proto2.db` beside the application. Keep the database, sidecar lock, sessions, setup token, and any local logs private. The verified startup used a synthetic temporary database on the configured loopback address. The owner setup, authenticated state, draft persistence across restart, logout, and denied access were verified over HTTP.

## Diagnostics and ownership

- A direct bind to `127.0.0.1:8026` reproduced WinError 10013. `netstat -ano -p tcp` showed no match for that port. `netsh interface ipv4 show excludedportrange protocol=tcp` listed 8014–8113. The firewall profile query returned access denied.
- A direct bind at 8126 succeeded. The candidate binds only to `127.0.0.1` and uses the same port for its exact Host and Origin checks. A controlled occupied-port test verified that startup fails before creating a database or launching the scheduler.
- On Windows, canonicalization resolves junctions and equivalent spellings on a local fixed drive. A nonblocking OS byte lock is held on the persistent sidecar. Database and lock identity are checked with file metadata. Hard-linked files are rejected. Local Linux uses supported filesystem checks, an exclusive sidecar flock, and a second flock on the database inode. Linux execution remains unverified because WSL distro enumeration returned access denied.
- Windows denied file symlink creation with WinError 1314. Candidate subprocess tests covered absolute, relative, case, hard-link, and directory junction paths. No elevation or OS configuration change was used.
