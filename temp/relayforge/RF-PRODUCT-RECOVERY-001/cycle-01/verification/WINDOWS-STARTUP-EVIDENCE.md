# Windows Startup & Port Diagnostic Evidence (`CMD-059`)

- **Candidate Commit**: `7d72994b97637e57fb473c7ef9e0fbf2d0f24751`
- **Excluded Port Range Output** (`netsh interface ipv4 show excludedportrange protocol=tcp`):
```text
Protocol tcp Port Exclusion Ranges

Start Port    End Port      
----------    --------      
      1691        1790      
      1791        1890      
      3039        3138      
      3141        3240      
      3241        3340      
      3390        3489      
      3490        3589      
      5241        5340      
      5357        5357      
      5358        5457      
      5458        5557      
      5558        5657      
      5658        5757      
      5758        5857      
      7914        8013      
      8014        8113      
      9028        9127      
      9128        9227      
      9246        9345      
     20000       21023      
     50000       50059     *

* - Administered port exclusions.
```
- **Finding**: Port `8026` falls inside Windows excluded TCP port range `8014–8113`, explaining `PermissionError [WinError 10013]`. Port `8126` is outside all excluded ranges.
- **Loopback Bind & Occupied-Port Rejection**: `python -B app.py` binds `127.0.0.1:8126` before database bootstrap/recovery (`serve_application`); `test_r05_startup_fault_releases_ownership_and_bind_conflict_leaves_no_database` verifies occupied-port bind rejection leaves zero DB/scheduler side effects.
- **Startup, Shutdown & Restart**: Verified live `serve_application` startup (`http://127.0.0.1:8126/`), shutdown, and restart on the same synthetic DB with persisted owner account, draft `v6`, and queue jobs `#1`–`#3`.
