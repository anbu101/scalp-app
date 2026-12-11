#!/usr/bin/env python3
# =====================================================================
#  apply_vps_onboarding_design.py  —  fence VPS_ONBOARDING_DESIGN_20261208   (on main 43d07e37)
#  TD-176 — design for onboarding a new user (VPS or desktop, laptop or phone only); docs only
#
#   docs/VPS_MODE.md   new section 11a: today's manual steps, the one admin command
#                      (onboard-vps.command), the first-run setup screen in the app, a table of
#                      every kind of user, decisions for Anbu, build order; section 12 notes it
#
#  Nothing is built or deployed by this script: it only writes the design down.
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_vps_onboarding_design.py
#  Options: --repo PATH  --skip-tests  --allow-dirty  --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "VPS_ONBOARDING_DESIGN_20261208"
ITEMS = json.loads(r'''[{"path": "docs/VPS_MODE.md", "orig": "dfea251d40319f9b2796027b32dfafb5b32e708f031359b9248e0a004e3a4b96", "new": "0bb624dddf3ebf0fd9e46f9397638fd968e154329d87ce08ac1b2cded636f95e", "exec": false, "blob": "eNqdfVt3G1eW3jt+xQm6VxugcSEoUhfAsociKYmxeBmCktOTlYUqAgWimkAVpqpAig7j1SsPWclrZh7zPP8hf8e/JPvbe59TpwDQ9qTdkkig6lz22ffb+e4/tNvmy+VwdHZxfDI6vjga7e3uvez19t6Ydvv72p/wnVmkk6hvslWSxMmtGY7D+dJcR9kiTsK5SRMTmk9xsvqKZ2u1nZ1hERar3DRem+NobDBes28uZ2EemV2zjOdpYcfa2cHrx7P4PrwLs29yjNAycWIuDy9PrlrmJsrjSWRmcW4+nX45MWfhuNbIo3ER02t7YbNjrqI8CrPxLJqYMJmYcZoUYZxEWbuI8oI+pH2cp/cd84+H9OhtTJ9lZmfn+rjde3Gws9Oh1fLCctP79e//8sLcrOJ5YcqF0wIbgM7ny+PD65MrAc7e7uuWwRCverSxNIna43SxwPRxkhfhfB5lLSysCLPCHC6XtVUyoWnzR5p9MWnJG/N4fGfy+DahRa6Wk5DWax7iYmaydD6/CelLt9HeLnZ6PYvMNM7yQoG9pGfC24i2vIjyGr9a0CNJ9JXAG80jgFu2474L/vMcr/6XwCzC7C7KBvypnAj9lNBB39MyCIYpf+O2Azj9+q9/p/8zrlyefrq4Hp2eD68PP33yoGL0GYFf76D/Ys+cDq/75r6319ntHOyZcZhlMe24eGYzACJ9V5M1YTmTLcvBqZRY0DL1s2cerDex8guCd5TcElqY21WYTbae8sn5h9Pzk9Gnk8Phyfox78kxCw7qSEs60X+KsnQyC2vheJyukqJFk2fp6laATQccJePI5FF2T896p9kySyaGfTrVn9LsDhCnB7e8RHg/iZbz9DGabBzB+ejd4dGPny83oN/gNe83zWdFq2WcJEofSXw7K+aPBgi2WuYbkOgTKAB/D5GDHPTeFhy1oA3sSdFINHhm6DP7HX+8s3NGZEzIb77weSlGtgg/sbE8XiznjzVB2AciFbNc3czjfMbHGFVxX9CUpg8BECydacZgpEf8zWzJe+XGQvglnf81uMc0nhMbSeeTXN4qZnhlSqc2MXlqpiFtNBfkeaATITxNaMn5akFomqULM4uyqFM7NMs5cZf2PEwIkQhdaagcU07TzKzozHIskPYdTNJx3r1f5l1mliPLLEdpMgpHdH6d5WQadMxpkdO0q4xOPM5r5Vv0ZxR95cmI+GbFYk4PX6e0JByYAP7y+L0Jp+Bn0SQusJ246NeCepeATmgUAhZ590Oa3tLWjwgxF1EnXC67R0QmUVLkXWKmF8PqA3Vi+rMonMyjPH9LB0O/Jmmb1sqfEledpilmbLeXWZwU7YK/fPtHdmvqOIN+t/vny5+Ou7+x03rQqf0YRUveZPGQAp7EOJeWjdnTfADDmoZjAuF4RgdC51Nrt9u12p/+ZHrCLkl2hHgdGLUMs/A2C5ezWu06nYSEN+F4xocGYZRvkWo0f5yZ9CGB2DF0wj/FySR9yM3lUYvRP80mOPKMR/oxLqKapf8Q+E5zTLJ0OY/AXMPCEEbynohIinhsTi/N8OTdKT35z6uYcI2wITF1K27rgouEssQUSYQ0GO0Tkh7Cf/KW+XzalKWzBM7oTIkshJ1a9oEvmG6IqxSZUC8dJKBDC9KnaF21mKCInU7jrzTI6SVTQ1wQcUZEMkkq+xGoMszSZZTIdj6fCokIuAhULQIQwLWcAe7EmbPadRjPwUYiHkEew6jzlM4tE8ikAMyjCR/CO5EDaTIHo52sMiA3SywCIlFL7p30HrFQEKd5AGDT5TKa1GpP5hhTP5HoL8yEf6w90Rv8h769IhiYj2kOqolU7QBp044cF3nRpPcv5ITt/vi5RikzCRVZUcFSH5uYxLxjhorl34BUhFTpAHFIn29ISKzM3n5nd998ff1y9HJfjmieEmxK3UXmGxPDTMwtHcLHk8PjcmEHWNihma7AabNwAuAQPtMuji4/d68OzwY04kMU3Zl0qssjFYHQnxbjNAHA30ECH4wJ54hGilkuyLoICxA6oxbv2k7/EtOrzrRPOtNLn/EKDH7KaOdCqQAqQ0M0Lnr1OMrv6JxM/Spa4DFB9q3SkQfb2WHp1GdVcascb+jzLbNVhpP4WJOqVqQ+vxq7goFZxMQ0eGVFms7tNwcba1tVZS1hsyf/VCS/UHUC464LYh34JRFeKcYA6vfziND+LE3iIoWYjUinZNYn53Kb0qQ58cOkEMyUAfXBWCV8i0Ybb8JzOm0rSMbp8hH4wqyMxv0mtwMJI3QgVI7WYrqerCKdqEHj6+4YP9dmugFXJLIwP345M3tA+tNkEocsN632P6CdF+A5NOnNI/GEZFKeHLF5eoroqcWMlijmNhbEmsf3JKMjIDcENy1XWKBvJtCCjlZFG0vGJu2MKtoJSCCHEgV7G5BabtgIfV/Xz1TXX9Pz/7h2z5hIYAUtO/ZCZxDsdObRbTh+bFtsDghmc2ZKrDPGIlZIDBDJE0MAQAmsJLmJJeT+NkQd5838pm5tGlZZL1FRQPgE2+4c5oWIYyAhcV1RkzDwNE5IgxPlpGLt+WfRt9zI41JAZOZUYsboibTEJplEY9iAiod4JYKhp+fpi4KwszYvYUl/zbqkteCoaOuedYqN/TQjnIsXYpVgNxYvaOIZqUYk/dvvY4b2jHgmYxyDjGiXhD6YJUn08TzMZ9AOCF3jbJWz/XG1IiGOkylFOq/PnwWyT41cYDUJinQFq1ZELhbOor4UN6KvPqQ11QdUsSaGS2ihmonCLA9p+Uw2aqh02Epnyu/QGpwkFPJsKXF6igPxjz3CmITEA22OqLkwv/73/9t70eodHKhQCb92ar6A6xy0iNLvSSaZxuHZsTm5/OtRs2VedV6bD+8MiamWefMSP07i/K5DktpbBuFYRnBukIZAjC/MvrZq9ONxShpQRpIpIdWbqI4+mqQLkphqHLMFwXoVIDgcfiTUKaB4mJBVH3OY3Ky+gTZTQH1KIMBZwDI4PpJAUUNCuY/wOB4IJEbivEknVmubH6PHNo4AX/VN0I2KcTfPZ/gzGZEUn8a3nUl3d7ctltPMjtzBdwFvaxnmOfGrCa0DA4Ph3UWPokd0asYuFRvx8JceyfmZDq0iWE0fgj7tMXmkfRBR0QwD2GHpAxZmf9x/9WKv1y3GS2IEhA9BYVWx3YCHghOkbYbRmNSs4tEyK9rWKoEKQBxtQrYfCcFJlActOexwVRDgocSSQYLl09DTKcHGmIaAI1wW+MM7Jlgc7KkR6cYMms7gUhEk+KusNAdESCmN5lMcUlX5a5vreBH9DL3uMI/D7o/p/I5wlb+wuwPu7+yUsINdS98lNAodptq0ZHzQcZyFt/H4+Hzofdr5Th/+vlPkHfo34FMhJI2+QismLaFjzwjUGzNWCb2R8qQv8w7xlJgIUe5v94bRB4oCbZPGdtjL2AjFwTJi0oimBJaZ5dF9xnwmznQJZ4ovxpgsAtbWLSr+LU+TQFH3M3R32WcwEKUP5moXHK7LH9OxLQkogdobXbH0QxPQLDAcJ102QeFCEq5cgoF2wUsJVXcNQJyEM7pMkX/5YzIm/eeSTHBo2Z3eLlnRyf3GMvAhrYMsuEmekElAvO/ysDmgOcQRsPZ4R84OiwceqAy2xCm/6b/yRgfnQNoFkVAAqLwVoLRMAJcM0dIxGWVj0rke365Dp0WLCIZHh58uRyfnX95ORIfEq/Lhx4vh9dvdDv9Xfnp5cXX9lqkRn13/01sfd2XMk6/ReAj0f7sOie5NnHSXAjN7MoBuZ/mI0dTZ+DacP5AY8T4hun57IIN/ihdxcX7x/vTTydvXvTd79JS4D0qWMAk6ZrgisEA1CC1xw5MK7F+fBVhfsO2VWx0C8Heez5tVUdBy2T/Ji4Zmp3ruHlRgGvsRxnHmkFjsSRzg+xXp0XPnFRK2x9+zIKPVshrVx7rc+sko4rfa7ZtbeDKKYpm/3d9/QT+TbtmGefO2+7M47bp2CIPH+t1ub+8VH1mvLyxz/bkAMDiaRex9cquNiSYyovW+WFF2TDIlH0gCt9RHlQJObF4BaPu7ZKsovfNc+HA8T3N4+dqlelqxsYmtBLpSx6ZkpYFSHcmBSQSUZpUFhyNsiBkKoAZZf0hcMY/gDCki+pWBeZQS1MYFm6n1oR2czCCS8Qe7u9DQxhmcTHlTiZh+AXHUeEW5v6QNzrkJR2YoOzvEp0hUP8xoBXTEBckh85EWTQyW1QCsplWzM/E77lkW6E5FYjbrhwjUyyyOEUK9iHQv4tcfw3uMS/OWA9FbYS0PpxGJPj5FBkgWTVfQ99Mt5j/cjSaeEnnAViR9FPgPLE5lfuLrCxqZOBbD/ZM1YGj9U5hyOIRT9bYcHp+dnjsbp1F3J08T1ZuioihfF+lPQn0yEfOSPeg8YE34y5eeeYCeEolmz4smWdU4PnlPpvcr1lpnMb0uSuEwvI+URAfq9sEanW3M6nGzI6oxIR9p+sTUs4SlHPxnPZEoOzuiLc4JoZLxY98iFWkHd2xYMm6xV1QUxxedA7OoApU40W0I6WZe7pKJ1Xuxa58oVSEwxEHJAA4vTy2RlUPv4TU7lHz06iV91uF1HqoNWbFnBTng3noEcqTwNYI2bgl/sJfyN9rhKiHrmBlRKNTCjI7xj5QRSHGcGA+dA54FO4EYW/O7GL4pYG08Z97K73bMhULTOYqsfaIrU8sX1hOdD02Rz9IH+rp+PfxgYxETQqa6Dk1HLmig4+je3YbFV6qOPbhXrcaF3doV27XIluFhKMHgDs6OKDYoVhaKSckqvbhIibCc4gN/MnQ2N4BqQn9b4bQgih5IU85JsWKxxAtlRmBn+oYnKY/HLp200jCGd4FUYDLESnucUUEAUHWjiLUVT+aRQq2yn7x0NwwkHpI48s+iZQr1dB6zl5KInTQ7OgOdRdzjZ9dnGAUhIrW4NK7CQ6gPXc+xpG9mH5d/+YSw5zhcIXyXMrNVFx3MOAKAb8jRW8s0j9nV3zHvsvQOkU+wRQDub+kNGVEnF8cm/+cVIWGblPSW+XB9TWMSXY5jdl5cnx3u8YdETNGySTMIho+LqhNcAf/I/uvIae9ikWJfE7iiQAC8AOtmpCUWbDwIhEg54HgHLazX6/fISPRQS6PCLavvQwA2GS8JF4We98ngPCP7cUhMY1dsyRVojWTUq84b+hW6zjwlkJEsf4UdiBEqs2tEjEZkvq2GHhnw0ErNt6QZs4Y4LuYOh0QtbCqeeK4UKDAPfsSPJnZeFNq1WFIZmZMR2WHCSc+edbqU3ohWGTi1GpqCg1UEVeSvQsFJjatNyhBroKO2S5lMtkO7bWNV+hzp1mMoM/lqAWcvR9DFEbwgPZFQn7YDr2ATUSqNlOF7AKzNur8N9wGCInNAhAjY9zcsik03ljCzDZV/40Gx7dM5WKfyNuEzEj5mxhN0YURX9frOkhDeAdgf7xO8QvqKhZX9ujNPbznUlt4pwlmuAgQ6Tx/Wtqbgz7sOqqwgBWRNIyATEHmShshcDL7NVvXYmaEFVXOETC+R58PPRFhfTocnx2/VfiEsBKwrAdmsA60yaG1+w3aQ6qu86iic05MmJdYcWFNIkSIwzudnueCXw0+nx2XAgH1IHqk6vQo2/+nR6MsecxL+98vJNWkj9PvwA7QSm87RVN8tgYsRERSWIirhTH3EtMTp4uz4lloCNI0V984SsBrlmjItmjQ2GS5jDjIqQGgTxPXz1RKglkd8gLFwQeZKYLp0goAcoeltFpFqBu2GsE2hRDRxbI3QX3zT0/PbgUZTuz7SFyPxcUQTPo2SzyBoZaztCTJycc/fcv6ykVGkQB+elxbMBjNAUeiB3UdKM/wwG8y/awy3vKWxqU3aZNImLAdH/ctfjL/ukjuywQYOATyzMLQJAkRRxA3fXVxcj94dnp+TsCD9ntgGHYaLn9dXyV3CSgwHnDQkDq+2qK/7ey1mR/kiIr2yz5vurGiYvOMw2IkfFpiBfj6i5SyWneIru3A4OQmTF/AdAibO2w622uuUxhfp9LkT2U72QecXtxy9wkFL5p1lEMFiOhPONXGH2yxcINJinbHIkTKGTZbI3GIS9mMSAmsshQTlXofAmTkGBJ936TZ3znID1yzRYhc+KQ0v2HWwLiFyd0A8E0tkmc+6eAuRQgAUblhhHJY7dGovOuZD2k3S9i3ZSRkkQSLZD+Z0am7TvvO8y1FZf7wfPWmRSAbLw2LgpFCVZelC+CA13odvAMLXjfiCC0eVmhF7fAggW/xa1hTCaKoxwwWHCXRp0B8YHHJ2y/kqx7rLaTVW/5CuSMgs4LgC9Vm3ug2xQnMt3ec25kDQKt3WXhSZcVByz1Sov5uDCt9nMbT9ZUbEljdrtSFjet9YO/rh4aEzswN26Mi7eJR+Ax9r6zemsbffZm+8IQGwEKHCXBGLhF5JJt0yjBF6Yq8dMP/JXCIW+yQu+Sc++idz/uUMcfJ3hAQP8YQGfDKnhFUpHohIYQ/nfuh82x8aGFGDHr2BP/vQyJ7Mwa78u2+u8c+fX3b233QXqWn8uXdw0HnFQeQ/93qdN/ypHWSPPsWf1/Jyb1dHea2jvO680lH2erudNzrK/too+zwvvf5S3t6zw9AHMg6x8Tc60AtahC5n7/XaQK956idDyphsxg5EH8hAewduoJd7L+xA+2/cQMQYT9gDhPGAG33CcRIByM/hRIv7/Z2dlgTzd3agkkDbHRNy5Oz1RSIV8LiMFMNPcslIhhylGzJgxDk/YQs8AyuWACgjBGINNm2FmBDR8QTCi/A+SyUuIhYr04FyqGV4S5a2xnLEx0cEvUKGwiyFZgU/uz4nIpWnqrt4EQTUQ5rNgVJRHVTNaghUIJaq6UozYkIbB0YCBHOP2C1zZ2cgbrMHEtXsTbAuBjUsJf52E88RtngAU7/h5K2cOUCC2aCoYbWXTG683SUZnymmCkVx5Rdd/tCfiKR/msXELXFWNbFYDs+sf1+sRFKP4cQ5I8VvBfUFZmTf/LK3vwvLBBBXHYp98Vgo/1AqT3QCnxC1holnF75IEWW7IcgQ/YIRTWMOT4GeOpzHAlfpws6JqLeYNKBmPSS3tPc8p7geneiap+mSrC0oJ6s5jsgK6AuSb7Mwi1T951SkC2LkwilCRjzWfji2fBPf0sknE1IAyb5UrpnP2RSKJBqPmWRxhGh34L/qw1lTlmjZpK6RyQbr7YHB3oMJhy8CO2s38KAlXgvr7CHIqE0Jo4VYPeNQX1gJcjqZYZhf/8f/Vi5BgBdeFbPdnMc3GpjFsiWkJ2dCjJBOzC6hDKRKyLRk//sdM3TZXBaeldQv4FAlzat0X6l3kQQYXOQ2dJJplrKgtw7dCDTZ9vD69OK8Q6ZAy9SHUcHS4PPS/JXESLkSZL0SiSLLrV+6lQg+6tFkxTm3khPpXN/kawlrDfUJw7HAAKyX+/z17/8qiVEkIuidOumcKamCr3d3IfofSEhFeIxg7AtZIscJYeScbPos79zBHc36CZZ6YbNZSiB/Ix5SGaeSNcdagiakMWGKTg2bXs9NvhItgakF70dfI9JcUrt5PgXxLc81r60ORUy8zfIMZzjwYMI7SCWsk1I6j2yWp43EIK1Sxid4WYf3yM6IGI1pXJ18Ovzr6OrkP54cXY8uD4fD649XnzlJafdN72BgIiKMJcxr6GrbFB2cQlDnoO5IljmaqgFUp2POVlHQFHq4SEQfgv8J0E4TMAVs8XaFVIpwDvXkUXi3OGyUA4TWJ5dmHIlsO40MLu7QC6+6OKin1+7sqP+cDnY6pcNawLNHBvK95/TzccKLebJ3hjNoCYEkE9B5n0gJ7F4eqdmA494ks476opXRAHUsKrOvD0uLC8mh2JJnDdKtegir6RrqaBe5ly5VfuTQqCchMVlZC+zOHKasWP19mH1WN0UmN62qVU3rtB97LOVAkFFkOLPdhqdHNiVzo1gtgfBHKbH80DSQ8UvTxFlBUjr+WUTpt2R/0qkVYbMapR0Yeockd8C1AN1wMXm5T+ykkpzIlOSHaNfjsK3SKRBCna6kkBBTFAOODz1ACiNKNMDEOZVRycbYiHLgItosKBFrIi0iDsm6IxYzjpdwKLmMYUkDQQowSQaFgGW9sjP27dk4iOdYZthJrEeTStnUjjjfBxkV4nj5dHp0cj48GQ1Prr6cXL3dCA++EdtWnz67OD+9vrgafb76tPVRdZOWyZ02zyF0Ljf6eb6OkYR+VYRswPnFwnYGemItHwFVBj9c6+qIZh5wCYa8CDnioGwetoMoakSBhC2S7wx3WlLW46hP0Abrg3meTomrOC4Aixzr4BGsZInh61QCKxhDWB6wM4ZhfhXlqzkHGGCGiC4I+wKfrmXmvleUMJLn3giS5cKMY/glALGinY+zeFlIWiMcYk/m4kdW2INlvHQuyXbmouQqdxdIeWc3AKjBR22MIHjHWqAkzb1DFOQJopX4/C+9A5PD3WtOrq4urrpHV6fXp3T4vgxgx6FRphGuJjFnn/FY749FMzM3pOZi5wTUgoybvX3m6YjFyw6ci45+/q918aPU+/X0rt6qT27kp/8W8LOH5Qymfl6hGfHV1lsislf528/nh0fXp18Or0+O6xtaYb0SsYJo50gV4QI9a90zjBQ2THySZUDH6OuSfoEzi7dFdgUvrBqpXo+pY2ufUuIkfXW10TFldmCav2tOJKLFoZkuEm4kqEE//6Sehi4843Dyje8G7D3LMWPdRfeqifz1cqWywDPiCwSAJ6ew81SS20igGMO1IerEWu4pAcJPPm2xTUJWmqpxIBhx17AwaCEN89kUbZtipxYNUwmXdxCBQXFVPdfjGhniDwsyEaLObYewLiOKt9g+FiY4kfy4v/zFfiAuunb7ftEuHkm3uP8Zv/zczkQuBM1+rRYEhMH5rLa4I53CtJemWyyW7GwYF1+7eTbGeL/LwQmcNJdpfzXto40RarowIem2Og0RmOAiPdOemi3MvTKMHQL8pz1BVQq7o+04WPcaqsnf61MZ86dNHkj86/zi2rLA2niVEQPJn0sLERp1C1pg+W4WgLMU5S9RmxAWZX49uygLrj7xkuxzl2UP9nhIfI7AKTUqT6VqTHwknkfbvDFgV3oe4WRCJkYOBlKmInEW1TQEsw3cbpB/5yUm0TO8PTBUUi+qr6sEKZW/oLe72/kasGUCt5zNdSJDlkQQUoemxHIfCDcxXrCesGQZBY455wmzewkD2AR2xa3FZtbZk1bMhVxq9VTVwcNlPFIbjXVu2cTnUxHljkGB63L+gIOWlgEgqftvwomCtXMPOLz6QKP3HXf7jj0gEKxAx+9tNs6TfXItlMEJ6rmzUtTpQJqZ+Xh9DXU9S7+y1ouMJUYVJMnAIdRggQqlAzOzLcIZGwxdByEiNUCAzAWIy/WPu0TmEb5jKNi6h3yGrHHCOk7pMpp7aStS7FFIaevfOI/DQyH4D5VRPVM/gfVpehzW0S5C0rt4RYwLGa9UWRt+47XZlBkiglj0F7g1Vb0xjQXK1szpxSUxT9LSF58/nx63nJPrTB77QIZOS5VoCXvo++2YtIaBcbmTTu2a4e36jcQ5U9qy5Gzpa3WsxrMbpFC29D0PXFUNu65vIsl6i5N7Usgn63iq8tauaRRPNI9PvxiN5zFJc0crogkuosUNcYsZ6TlPklZKCKz1jCV4OF4ihHw4mTj7Y11N3KgsYadnWVoB/UyNYdplsJnF1fIqNolySX45PJeIHfya4tSRetCJj3LIrEHsAwpsIVUnml7TuB6O3n8+Pz/5NBoeXVxqHc9u7xWpoZbNBZLnN+IqIIbSPCpcYJAG5Ew7G5rXVEI5wDLkzsYpzFpagz6iCceNjYzCgO3BLVCQjO2WM0DUmaJZZApAMg1kNs29KdFGSjw0xdiwUHuWYjwyaVXRiQNh3XWYtDZ4o/NMcL1CXrJiLVDx+OA1pi1TGGCjIgTIKmE8fWxZOLZY28HBNT0GGU7u4xxalhYH88HY2jhlDi/8SieUhXjFxEKMNl3D/MWmlMInXI1xVz1zG+wQMTNiHqh2lbHe8QTEBr8GWv/mqvQ3t2+35rP+S5KIhoGp8VPNEwlK3mlfA+CCS+SwBC0mPQ18N7WwJUjzzgh+lMZuE7z0c7V6yPo4dChxOdm9xsiGMuNbOsmlsOfc3MWE1xPxWuE5Dr2RUEEwgf01uWYJrOfxqg9XUqbUq8F8rFM9MpTBS4nT8ykKMAL5uCUoiflsLrYCKNa8rC3CW2E6Uph6eNp6/mB1N3SC7zibsTzco4w0W5fIsy70OCo6IQuq8dPh9dHH44sPo6uT4fXh1bVtgcHRHJdJbqGWJu0psYdVFgV/iFh5KRdLFCuzviO2IKFeGPtJggglx0kDxSIttgmbTtdpSC+L7bpU4/3xaHjx/nr06fTs9Fp0nAs6Tk+TfhJ/wOvd3V2Co2SR92H7tnNaDMF2RfiUZqiT9nQ5GobMmXQKx0w0QLgcpiIxuA6qCLY7ZIyWOGcRYjgixN2S/eeeSi35VYe0iOJBku4FYbQYReIvlZIO52kkxRMuRjJ4VcorQ/JaKqw5pWiwd3FSFuRuaLWoeq5os+IDQZkNV9lgeWJV2ECZuC85BXwajqPSTwKi12ddqpfkicNPgt+hf87Y+aIClwCtRdiaSrg1AX6LCAIsQheigArCFob6gofDj5jyTkuW2NFhi49k5oFzaEpFk0aSK6qreoK98hfp3OJqoi0r3+dpD+fYLJnM95Gzi91Yfal7ke0FOXLTPgms+qx1Qp9W6w3S9B9QpKOHKgEyqSuXICn4HtdXiQ8XcpdjGSp5S5cxGLOel2jbFn6e6/U1gvkPTo4THmrmKgrw2UKfhAJBtuZEmsNTYA3xDVQVz3WXV9wSrHDGAxul9oV2vPzeGRpnqICPOcO4zXmmjIjSoaF7MiENon6qM7IFAt1uuawDeYfhNCTJxaYih21YB5TaOdLL4TN8YE25xT5yfNwtwvwObhjiAbaULh9nEWoPbFTQOnq5D4dyUaTg1GrH8VRJ3csM9h4RbNfmIb46wMGHMLFfcdp/PqgIZM7BZ7VA7SmodQNfS5UKidAU4Q2ffxYVqyypKuYuCUeyawzkKQ5uIvn5ouBYg6Xv1l6xaGz8xGqPE8lIzW3rFhstYE1brMqWlXdM4evWlEuLL1fKDT4c7rF3L72D4A4RopKEY6ZsD2PfqIfBui6l/JcHIAuFW5xIVBHVWbTbkzCPSY1hb/e1NVjoEHIyBZYt+Kruo3mZP42uJnI8W5owDJxrqyy3APF/RDCT1I6bebTIJb1N/Bz0aF+raBGbgTZi1ipnwUisaDk9Pzo9PjkXadzu9dp7u6P3Jyck7RAIHY5OL0dHnw6HHxENbXoltzz40nr3Jfy+TB8Q9lxBBcpX2TJDTsHF0OW+SxCybLsjbTLAkwGhb6uxJukFhBYppEM8MszLUC5UA/bA+0yqQkJ6hFpxyp7+iRKRxiGsPg7qwyjSK0q1P0sLSkuVMnLhj/DBa6m6pK7mZRon0HaiMubQjSUswd+2fVaynpU68NKmZWNxD4TApaR0/mywc/CPE2k5iTms9CbprFljzhpcFWnbllWsFaU6K8t6lwaufQIXAEy56Qi3UcBCzoQCWJJJXIKBGaK6Z+6yUP3ENc6YTRHwX2giGWcjLsBpXWRcEpV+/V//0/z5DYpVDrqciiXZhV+ibBKPOd0/Ylrj4g5kG0Jy4HTE/Uj62EwyXRhRoVsl7SIaz5IYrEJ6CTFr8VoP7AuX7NR+UplKsFhYes8fQoJD/Q6dcxaPjLfcSqXOYKk/exB1v23OrlZSc/LLCaxy6QvCQIXnQRxvWr6ELMz54+g79n6JMjqVvJegcxPetb97f3J+dPI9lPd22zY+CGxypGRW4Ej93mzASE3E0Vr+Pu0lQfaR9hJQ8dtUkl3rKNGIpy7RqRrUbFlj32b9T1PE0gH/7bosuhzkLkfAinSOozWeL1ltSUxsS1FtE6QeJ6qZCwVy4yNnY3C2bmObpdFaL1LdUs0ZnCTEANMEoa63XiXqd6U3g7QMSRIoNZVvrfPjOQ+H68UBE9ZlcvosYOAV1FkpKDH90ktlP/cr1wauzqas8SFd1uTIc+2yw570VimDC61rhTOM6OOm5dncREL7BbJdzcmejGI9ZOmK7qrZWiDMq8OzLjKbymZNHKhhCq3kmd3nXti8VUmgLWN1q6XEZSSzJoP/sF1k8XI9ICTLOCH9mQtaXG7trU22Zf6uza0qFNDrm1PHJxGh07Y34PgKA9t/sBFw9OLXv/8bGV6I6wSStGX9N0gq4gAq2nBkETPVlVcS7vw6eSVE+i2XaJOdmKBPn/o4uMGgbUtFj8iqrJUOKqcd2pp3D8G9OUosFLNPRICHj5WaWrFfxB5ruD4HLemAIAaDaPjskXumf0GxrXOAfGxQBIRjOp1Ei2WKJmkD3mobYacsWoZxlnfAy2gb2gaP0/wVFkSyMfqR9R2HJSq+4QoZv2jTgm4ZLyNucNUIpOhSCnY6epbgk9zLEc7obNGFATnvPqCezcONvb7TmCvNZ7bgyXFUsEmkDyCl7MvFESeUjU6PAwOOBmRJDPqxkWld/Iabh6nvVNsdcCFs8FtOMU3KElfWAMrts+6hUJsdsB+9seGrYnSGsASjEnOURZTY6ls4p7A75Hgo9AVaYGmgpyWCuPINOjJpjXYiLmlsbMDumXY8cYqOSFFbwOmfxou+091c46zNgzhMSvtNNJu6rZVf0/GqZpNz7FmaYxMq5iLmsqiF/Rz6gCV72aDgpGvEKNVfLMzRqCgky4mk1SwsyVy7rzIRSj2TYTs2J2BzVWfoFTrljwvC5ruWnOxg/VhtAaimFHQMWvzJx8ssuo9TUtz9bopWXWCd0z0q9keb7Q/S+TLJWVFi5Cj7pp1SpjCz/Biz19oq4h523JDm6wChJeAk9YBHkXRz40W52puta1d0oJNWy2yzc9TvNJTVpGPLJKQvKuzPo1NOuA04ENrm5K0A0TA0ci07uw7Mdm7CxmrNmPrhPE9N2UVSm2XRkpp2sh/q8mNO9C+B7e/uv5cJ29K1rkNn2rn9OSjZP5uZt8TcaQrZ5edT4sFQqcDIAL1cXMPSnsCTLtIni791ZsrODptLaIlT9TrQ8BqUgBBNJp5/LJZIlYQHbF2edeJJ/VZ1E5xWya0xtlVMBl5F3QhdKmVeqLnWLU6aEe+QoTnisUc6MQboaHV82bSWn94+WUNbDA3W5E2TO1xITsI0H35ylSIE7NnqhktEQlJSeru9bnXrZW2ibL5rucHWFcDTvZqkojSg00XlhKo6QlV0lnJ202Bj4HOrB7brpKHIzg4DXeQ4OxyXUdIqXasbLYoIge68lku2/R2wA4ncxIkjNN912gRKEm0LBxZn6rNs/r6yKzrGusqStzZKKw2qYiUKHHo1sZuddL7VyjypjOXmQ66u76/0v7Oz42NkaEg9IQCzkSR/F5HC1jEX7KZFayZXzCumFemP0mPK/eogKJ9U9RU4vR5JMwVT2V7MSvTepTWxDBT6kS3AoxhKqvBEPqNnicHNYONJb1oxcGkbmjxdJt+p/Gy2qpM6AYLBWQ5rKiKJms5GcSwSeJUg8Nbv9sbR5T+rx2z2zvELxR3NbuMCpJxUOiOzPH2StLYnhfdTafX2S2nMtYwifRnTnNDxsFY7FNN2uYkg4WS4WHJVQKp9C+kEGaPWOV4Tw1sRjtYmqB0qJbkFr2JQS2QBKgPotJzHVfR9J+idmMfY1mkmbRdypSVrD1kfjSfsTWMfnigNkxNvt8MCMnCfI/Th6je50HMBn7GvJFgFhHn+mtDV1gLvvQ5C6q9VzUnS+YMPJxq69WqCB1vDzKaBEsAihJNSyhW3aR5NFJEgJWZtUMtgA5sAIT4fNofWCdx7rQ1qQa8lFkwdy4G+ybdWfPuKlY3TczH8qtLiq3CFWhxTl0oKAFXc5aIdqmujop+hSv43FiuF8lLkww1m3gDmVyS4GDmlgrfl/IhcD0liwGHEZgX6LdKaE7LEpTNcqJWyYw5Oc5UCorbaAiAtQ5PcnwCtGDBHXo0pbxYBW30PbBS7gWTcIOzrozZN3t7d3SW97d/o74PmlmyKtVe9aDUEkB2jJ2P0ersakZP6MgeItc6wVcz93e7rXhNSZrhCP7cxmhRVxMQf6M1uGtUcdBRzK0JLqYDoTZAO2KG1z91Ku0TjI3ec9mtJoyJyGkjgrVX2UxHnF3LbSLodSn3ZDSrgdXk0CZrn0qOPGn6ecXcQ3fyjptLfpk4lJ2nPBfIeGlfT6lcJJ96HKPyi6c5Y4touvUCyXFt5PUrkQtodmkWU5yCiBkKnHmDNF2THb5EDQUlv4JjrPNfvDewxzI0++AQWqw+qU770mN8xbwxpeLsYW9cTboISM3UE8dfwfkmHJl70Ndzf22Xc30MPfTVqbjrm/Nm+xc/cSuAwG4aNQkrng9MlE5m+LmbdivBtULZsDDTdDV71EH0ney/7L3aRES7dJ8U2Z4GBapwBt+/IkWcBGI5DkTuSdQZdFDIJUYoHzsxG3yLUZqdQYtnDUUie4Ebp4s6Ode95hYqQG3ASZoiKkeSYrZJJhtAz4kjvxI8p1WpsPsIl1eSmMZxh5+lEClxV6KEatr9jCQGIfV9aX9INwrxCXockl7zcJTZjhv/4KeZ+Fnj1hg1QxJL8PozyyDe57bIuUyrnZd8LQibJWqkHH1WcM1smzSQvWPEGBkcSLKD3QCIA2OXV4YezQ0MK4PhuJEQh0QVFdDq7fRhxWcQKLteclt0Y0O9D24W9QpY+atm4Zza3PmVTxcclPt4nLmSGJSMtKAZmHuYFNyieFxvNOliYydtteaG0CGcxWpM8/tY72inmkGdmN9iYGCGdsHZBbjAyJVGYEbXAwdzi04AqQQjJ2oM6SGEdaXK9CGVgEAFQPA+B65uEZimc7MFNwrjV/cBpgb7HQ2xGTew3Ytdtazhiv2uv5HezuDfbe2o+83FHOi60tZPLxnhSE/Dz1Py7kZvrCMqX/vhK15bUdcXL2x/vboOPa2wiYBSXnetLyF3XbXMQZmGlZ67kzrE05ZZMt0bgbGuz1fwHzgk/h0Kt/Bxpyi4/wr9Zxl25kiZR2fYknEyqRqvnm87L3hgSUmaEvcmkLTuHHZR1Soeb/SYH9R+5mewWriyKpd/wSnvrpMINrHTQNAJ7u41rYy2VL5nVPCRtoLyOQTse5Akp4LO0sLJPyiZVkksLN3ulhuQszsNHCaz9+wTdKxZ0L3qloBsTN1pvjr+1D7448y7evx+eXp88I/oOSPR9h2u2vOt7nnnDPoKrt9raB485a/W6AAfM1VIU+BBW1Txe8FLRai7dtlhuz8wJrNaJRGp7++BN+zU6DHVyGmHZidP+6/39F0qmXZkBCiQ3vZPx4Hn5Vh2ykk3uzQasyI1NpCdpJPlWsIH6a2qfa+m0v7vfMUeEwY/StTo36Avg+imzU972vd7ZGWKnb0Ec/HBb2ofS3ixUj0+vhtwTyX6AMCl9Anb+jJ4BAz0AM+qy9i6tc5z8hPrPbe/gFnGSH8ifrdi5MVKJwd7OoGz10IWHQcq4u1LESL90xesIcMM063qZ//wzTz6K9ZoefBJ95a6D/DNxrVEupf9WYpngdp7ehPNKwbjMoXV+1W9M8OXkanh6cY6AWLpsz1GYD7/U5CYokxhvpPLOKy1kIFunmUwAlw74kO5uvWodu9H8q2o7ar3TSakohFPac9mpPKQJ/JtzFtwmnuQu6VbjcAmXCfstONsgUE3Nto8MbX8xLy3N3cYj0QAaXruVSJ2568zAfmdJRM0im64sTZ9ukYataBj/HNm+jpKbsNdBc0IonTaLjHWtV8zQWA20ioXoNj2uQBzILSkpl/NyT6+9g12r8zDvwSh8UcwjqRMy+bW3H5Ec8FjgDSVDrEzd3taVJ7QMzzIuCYCs0YZywm8DuUBE3rEePHvngjYXIsp+JVdLkOrJ2uIr5MDsu88G7A5FbikHg5JUmvkjpj/2m20itMnOfCypyXcfBd10qU382pYcmCJLQs2738WT79ESpLerSTJIxDlgZjH1D5mkCPcS4Z7kkZRZ6f4ZpSTnXXoTzCVHi87gBQbitjuQ3xICMo2D3VeKr+C5pZxGDkxvH11fwZ1zE8Vs6z7YYP8hEg4l2m85p0NnWYvX5hXFXVqMDdP5xUszEzWD88gmZFuvZTK2uCUeiu3qcgXHpM5XGwCRsDoOHss0ti2E3YPFWgUIAmTcg/sF6zNozckj77n8sXBJcrwp0XACSji3HXGIPPDmgO1QDbmqWS6N8LTdgkuALMsVRM/lHnVcUpBOp3mMkg5bVb2ml3ML8k3FXwWU9jexxQUd6/NVAauC4O1uYCRDFLGo6VTPCdDllPLER6E1NXr49s8NMiDNFiwVPpF3+ZhG8hu8TbDubDlp+6Op/6c2T9Ue8hN98+dh/Y+IYh7Wp4I/MGw7VUK2CvX/zzxCbY4hQBc2WgaXF+rhkNot26CXJr1BBikbXnI0iO/9rMl7xFKYRCRoba8QQkoXrrZoVkydDb6td3GizQbyV+CtlJ4xpWbsucPEhoXdqrYV37TQYpESJS4XABOJQzTmK5cGZQ9GR7Op8466KjshyCy6iZOJ8gb2u4o8kUmelyfrkuSYI7aSQuRXnturI21IV/FN9dIyU8T5kFiFgieAVb2FlPZpSWxXB9FPvbctC/L1c+sTZIalauag5N+JblE5yJSvWWlYkm56zR9Lws/VppA0YVXRbcWjrtFp6/pKqaq/+9Hzx+42W2vavXIPT6HznbC7L17yi/tOx5eEjf3+MzeAfbtx2RhfkiJal03TqKS51+H7TjWHC+VJSGyuk0jlNAOoKXXbZx+lPo82/VJwWpPGm2KzYSGiK0upUplF424BdGYfqr68hhstV6i7mY9+h/xNDYDm6CHj2gVVdsrS4cHNlUsmrzJ1qKbPXCpUKZC9iTixdUsB7wKuO9uBCOArtL+vq54VwpfkcsRnWHHMFgC7eBt30QTvdIr9t9ju9ZOW5Gq4BvdJ2NbqR+wLTuEGW/Cuc9WNeDkhWYkT9uLSZfjABKLQEdqXOZ0Ca+1RGXs7lL3EoH/XRbSE1m30qJtL+3G9grZs6GHvQSCE46TIEX4rAzFjMr4Wor7odtcsW3TOtLASX+vLXZNbw7ErWxgxcwha5bv3UQItCnn3uDsuCgstJbGzIEmJA3jiszbQdpACbc2Mb40UPZtYYep+Vcizrpb7VmeHYXE9k5tdxekSVoxUbvaJvYo5at8zh/aELFJ66p7jcbJKGdlGV/lGhbKZ36O9seuRM8aZzGfcGplEjN7Kx9qc06QacgjoUNyU9V/JvCLQSKYSJWtjV/aN2mVtiDnskTGJ4H0LF1FDcuoYWppkzVsIyYSLC84r50ignCop0LomgINRRTIsFEm9ay45OUgRR4MwsvSdnffE+NvI3wDmarIsoq1Nbukk5n1LwzJea6PylLRQhPuu+gICCz902uaUrfGDUh91bn4dk/WNHC1P85RYA5rlnR+djD58Prw61nLO3gGaVUy4GOA2bwqec32YDQus0a3OwiFu7jUub2tTL50YwUgpqABAPpLcczUHDTA0ZDUAfn25JMT1xPdaaaM5MKNRA5aH6LDiNGN8+udVXDh0BPZ4j/ECHXLZwmI7E7g/Bpa1DW1Qb03k+hSteQ3+R6p9Q+BK/JyVxMoTgR4XxOAzPfHWJ7GxKBLQzOg82b7HNMJZDMb7voyjomQDK0cjU1GcNMeruq/f1pkqasBB35xV7/n8VlrloX0ru168gr7+eixoSyTINMgsRYPKZsv2m0H97zwU5W+b057DTQt/Lq5eW9dGB7+TU182gHDt3+Wim6Qst+8NRFmVboAonag2l6zA5mWf00lXmjKg2iOQnAVY5R7xBu4sbW3cK8oGHwSOuyqUVGboZcoh5XO9Dgpt9tXZaS8ltbd/33CWNWflqS/OL0FFEMn3RjRFOpGCQUNs8S5bDRO9y6uXg7Bdwxcxi3TwbvvgaPbA3q469RqEow+VXA7C7LGsqel1POQauwNpQOPAMTRr6Dt+jvqfslVUiy9U929dIdxpmVJ4eAjJ/cLlbhLoVBqR7fnGkCuM2rXlHJDOLvteLyqFWlvpCeoukHqBbNbNEo9nm3qaht/Zm1AR7l1tfmENI9qLX6qLUjLEQa2dyvWxUln0+1dKdWoH6AVI6PIHaNMruay97KBMbKu9x+T328TWqb3iBrCZuzFnoL3SXD5Uy97ftX6twUYnsU7tdYd1f12ONjhNjN+KFe2WxGmVcDGb63FKMH7T0b7wUgUq9Sy2IKZTQ3HXcLYqWFw93/mVgzUsjuzFsnyZ3/xx7W5ZGhC3rEeaU7Li9hjaJIALnX21XkuinrGRoF7b0EsvRCD4Jg05iK49a5hbNUgFIDyVMLrwm0fUELFi/HJbjOX83QWJ/9PzD6Pjk+Hph/OtYZbaT1qI49/AQod8E+kkOzsiZr17OG0LfJghQ3s0PXWahbZqulbeHU0cKPRCiNgPtGPWice28bXNmGHH3TLCcfQJNnnhmkTv7Fho5Ds7NeihHoBbtokmMT5uHGVcPSFa8TDzDh+leySn5M7DJXEtfCcX/khhvRzEn2z7YHVU7+HaVRThsa+kVnu3ehR/QYszcoHEEgev+GBwXr6yJAym5DuNaszUNvOref13VktJdipTDXOtL4VZueREYLiaadNS0FTqli3xxvACOFc4sVTaqoXaGsnFr9KqEGhxDlXp1/EqlbQ5u5vNMrOW3l+d1yo8DYv3maG/qk3fUIt7OgqcMLArWrS+31YN/svqPWVyFam4BBhfuJeE55Xi+AnfeOG475I9CtbFplc84ZtaecmB4IE4Ougk+3qXKRxEaVl01irnkYpK+VZaCKAmlthE0OmmQtQc8bblalI5apjVx0v6AaO0owUB+/vA2RNafLdM5Q5edBGlIY+0fM3n3OqWI7A2y1qCRAuvOYAJ7yTLyzMuCA7ZzYOe3+UB496gcEUv42Qa5ec8qqVR2/TNZjTJTuT6DCKISC6lk5R+WYpuxh6360Rcon+ZSA8j/9l7nIqcl4eBvqO/vsdFl3Y1/mLoc6v7umdFU69WXutNcGQAQaqRaSTlapxmXs5FxyF5Wj5p0hT2a3AfjA1atKTZ5ORzuzh7R1FlWQinShZMNc/GetatTk+PcvqmXp1SuSsvd+4k28dUFI5DK7afI3LWGobIZs/XWsEkrqTMk5OMlz5G1KVpNh5Gy/WXHdG3834lHVovArWFW4jxcdIIHODaD1rNy1JttklNZZNgbNzlHATrqU+BNmS2mYCM56LIso7yk8A45Nsk5pxeDVcA7mxXhBYRC8LFFy1kwSUF0iRbEpzNpfrL8aEuqptyMvnYI+UOxDkbq/DUfjuuaZhjQz6rZKSvXij63R9VAMsObKqZFt4tn8TKrqRxcfEQ612cXsI5J9pDsEqUlC+31/R8PhibjzwL59O2ZHe5fELcwFHT8Bs3ANiDN4Vf46xNdrMqL/QEEHjYtYJMephw0E59T+UyuD14QkZf+dGMO/n9+n/+RfqIyB0g9nZJaS2yiGxCbIdZ5c6OMEvziGsCrLyS6x63qu+2VHJTjHEb/Jm0kSkk4Q/HJuWLOQPKQhRRxceldAeExcFsd2fnMsz1Cs5N6ceJ99a3PI0j1CXQdn0F2FbtvcBYnyqyEm8/2N5Pqs0IJ9jZsWiLTUsbmIbtetRkNoCLoaw85Ws/odTbm8sGohBjRyR8xfjiBCY2MZerbJnmTnGS+17u0GqK5DDnGaDHXs7t6bS/kNwzYYnmSUoFcdi2Ech6n1ca4WMoeVNQ2lraEnZ7o9HBenSCmJcX3fDac7pW9k+4YmTG/nZ5V/rFjvEcJpd2JlIdJVNXiftb7cpkK1efFAzCTEQF9CiBCaQlgQUcmXdi+giKqMWUUgfAIr2Bz3vOpUvlvQ9+Ypuw0RyXTzI742aiCi/Sd3XdHmg8VdUWhOoTjIFz7+5en22Wkcmy7p7LrtCqiq/tXT+LKhvwGsJIz3PUOwsDhvrGrTtzzd92ByP3hCwftwzIjIy9uvIkBj2xtobdq98UqEhdU2FvoqHzD7XsLVk2QipnEGf27nXXJ8ZWa2uLPSUBMqRiLsxh8cJaox4TFxuhy7KWQqAZ2WPu90/6QQsgBB6lblo2c1MFVY1zUV9Yz5LmZeOIfYd24oZ3cReiwkixD3PxoMjdlhNaLdzLcnOJjVdgOXqpi8tm5Ct5bBUHHla5hDW7S2igOtmLKLgHqlNEQXtaPEcnICk5OdtJqayVuDnXV+Eb8dLLfbEZ6rtdD2AnrmXrarxx1kpJlOxZ4JZSNnrG1NG3KVUaBmxs3KjeNB4P1dVi5aWE5ZmQsvSNNo+Qe6P55nFubphbVviOy4zZbc6CyNXCriuX64rihpLIPXiaLEKCLZaE1vnFXGXIktsu1qdblhrXllH8lnwW/VEZkmNDkcfSGOFBS+UNmd5Qvv9vryPdH7m2C0QB3P/ll2MQbYnU3LOmvBDL3aWVSXMxuSSbMyhEUthMLfQpUfn3wy+/0Onu7PyVJZjcKNvs64DlxVqDP3Y/t+uLtBeyK1lXXLk7O5ZoRyWaG66H1vxortcJS8jMrvk8ReETdxyy73Hyk02z8oJ6AgerZRQcJ2M9grmaH5GWO4ofUi7fU0+uHNeDJJyI+oRLlsVr6d/xJ42QRFBuJAOU8qfDy39XxnF/I4RbtuqyAzdtSy0iJd9J0CcDE9kmySN9rBdJw8PAWWL0DRdVMNnblsJszkZ0wuPihxoCxKn2jwvLJGK1Y9hb7nEfyynZv0dU9oOxfPkH2tx5RcympWvOuaqEU5fRhVB5Xv3B55FyKVWlB4VIg765fCz72xBO4UId9vPwHTLSewZ7GsrFaL4mw6YJKxCMZbYJeOMxylsuUMcpFAoneNyYpzV/8EiU2MJVjP4I6AiMso0ncxYX8a0476o3lFx7d0PCs5dUsyAk6odz4qgpwn96uaf2iKv2Ea+0eUddK4e8Cw+ce83BJvrd+G1591tmK8LRi6UHkm0HRH68m2+k0sa7UFT0uzxahlCF167tJK3GR1FRC13eifp8q81OoaHG0k/db7M6kOL/geeEUK6NMeUqcVzgtKWXR9mPV6uQB2vBG9buBx5jlRTCAefJtKXy2NzHTtn0GoRa65HvV5Er7bT4Is24O4hF2yfb7sV1KXmuHQiPpRfpYbn3FvTunjxjb75ckGG5WC0GWy+es8s6KW/dyvS+AEZsOyzxb8l0oJN68rpGbeuGgJa+Y85eJ/J+qv0/8dKMZw=="}]''')
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = []

def sha(b):
    return hashlib.sha256(b).hexdigest()


def say(m):
    print(m, flush=True)


def die(m):
    say(f"\n✗ ABORTED — {m}\n  Nothing was changed.")
    sys.exit(1)


args = sys.argv[1:]
repo = os.path.abspath(os.path.expanduser(args[args.index("--repo") + 1])) if "--repo" in args else os.getcwd()
if not os.path.isdir(os.path.join(repo, "backend", "app")):
    alt = os.path.expanduser("~/dev/scalp-app")
    if os.path.isdir(os.path.join(alt, "backend", "app")):
        repo = alt
    else:
        die(f"{repo} is not the scalp-app repo (no backend/app) — pass --repo PATH")
say(f"repo: {repo}\nfence: {FENCE}")

# ── parent fences: the code this patches ─────────────────────────────
PARENTS = {"docs/VPS_MODE.md": ["VPS_OFFSITE_BACKUP_20261208"]}
if "--rollback" not in args:
    for _rel, _fs in PARENTS.items():
        _pf = os.path.join(repo, _rel)
        _txt = open(_pf, encoding="utf-8").read() if os.path.exists(_pf) else ""
        _miss = [f for f in _fs if f not in _txt]
        if _miss:
            die(f"{_rel} lacks {', '.join(_miss)} — pull the latest main first")


def refresh_master():
    """MASTER_SUITE.md and REPO_MAP.md follow the suites on disk (a new uitest file)."""
    for gen, a_, name in (("scripts/regression/master_suite.py", ["refresh"], "MASTER_SUITE.md"),
                          ("scripts/gen_repo_map.py", [], "REPO_MAP.md")):
        g = os.path.join(repo, gen)
        if not os.path.exists(g):
            continue
        r = subprocess.run([sys.executable, g] + a_, cwd=repo, capture_output=True, text=True, timeout=300)
        msg = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
        say("  " + (msg[-1] if msg else f"{name} refreshed") if r.returncode == 0
            else f"  !! {name} refresh failed — pre-commit will refresh it")


def targets():
    """(item, absolute path, is_build_copy)"""
    out = []
    for it in ITEMS:
        out.append((it, os.path.join(repo, it["path"]), False))
        for a, b in BUILD_COPIES.items():
            if it["path"].startswith(a):
                p = os.path.join(repo, b + it["path"][len(a):])
                if os.path.isdir(os.path.join(repo, b)):        # the build tree exists: new folders too
                    out.append((it, p, True))
    return out


# ── rollback mode ────────────────────────────────────────────────────
if "--rollback" in args:
    later = []
    for it, p, build in targets():
        if build or not os.path.exists(p) or not os.path.exists(p + ".bak-" + FENCE):
            continue
        with open(p, "rb") as f:
            if sha(f.read()) != it["new"]:
                later.append(os.path.relpath(p, repo))
    if later:
        die("cannot roll back — changed again after this script (by a later fix or a local edit): "
            + ", ".join(later) + ". Roll the later fixes back first, newest first. Nothing was changed.")
    n = 0
    for it, p, _ in targets():
        bak = p + ".bak-" + FENCE
        if os.path.exists(bak):
            shutil.copy2(bak, p)
            os.remove(bak)
            n += 1
        elif it["orig"] is None and os.path.exists(p):
            with open(p, "rb") as f:
                if sha(f.read()) == it["new"]:
                    os.remove(p)
                    n += 1
    refresh_master()
    say(f"rolled back {n} file(s)")
    sys.exit(0)

# ── 1. state of every target ─────────────────────────────────────────
plan, done, skipped, later = [], 0, [], []
_applied = False                         # this script's marker is in the tree → it was applied
for it, p, build in targets():
    if not build and os.path.exists(p):
        with open(p, "rb") as f:
            if FENCE.encode() in f.read():
                _applied = True
for it, p, build in targets():
    cur = open(p, "rb").read() if os.path.exists(p) else None
    cs = sha(cur) if cur is not None else None
    rel = os.path.relpath(p, repo)
    if cs == it["new"]:
        done += 1
        continue
    if cs == it["orig"]:
        plan.append((it, p, cur, build))
        continue
    if build:
        skipped.append(rel)              # a stale build copy — the build re-syncs it
        continue
    if cur is None:
        die(f"{rel} is missing")
    if _applied:
        later.append(rel)                # applied, then changed by a later fix
        continue
    die(f"{rel} differs from GitHub main and from the patched version — local edits? "
        f"(commit/stash them or pull main, then re-run)")
if not plan:
    say(f"✓ already applied ({done} file(s) carry {FENCE}"
        + (f"; {len(later)} changed again by later fixes" if later else "") + ") — nothing to do")
    sys.exit(0)
if later:
    die("partly applied: " + ", ".join(later) + " changed after this script while other files are "
        "not patched — check the tree (git status) before going on. Nothing was changed.")

# ── 2. git status: an uncommitted change on a target is a stop sign ──
if "--allow-dirty" not in args:
    try:
        rels = [os.path.relpath(p, repo) for _, p, _, b in plan if not b]
        st = subprocess.run(["git", "status", "--porcelain", "--"] + rels, cwd=repo,
                            capture_output=True, text=True, timeout=30).stdout
        dirty = [l for l in st.splitlines() if l[:2].strip() and not l.startswith("??")]
        # a planned file was just proven byte-identical to its expected base (sha == orig): only other drift stops us.
        _ok = {os.path.relpath(p, repo) for it, p, _c, b in plan if not b and it["orig"] is not None}
        dirty = [l for l in dirty if l[3:].strip() not in _ok]
        if dirty:
            die("uncommitted changes on target files:\n  " + "\n  ".join(dirty) + "\n  (re-run with --allow-dirty to override)")
    except FileNotFoundError:
        say("  (git not found — skipping the status check)")

# ── 3. decode + compile every payload before writing anything ───────
tmp = tempfile.mkdtemp(prefix="vps_onboarding_design_")
blobs = {}
for it in ITEMS:
    if it["new"] is None:                # a deletion: nothing to decode
        continue
    b = zlib.decompress(base64.b64decode(it["blob"]))
    if sha(b) != it["new"]:
        die(f"payload for {it['path']} is corrupt")
    blobs[it["path"]] = b
    if it["path"].endswith(".py"):
        f = os.path.join(tmp, it["path"].replace("/", "_"))
        open(f, "wb").write(b)
        try:
            py_compile.compile(f, doraise=True)
        except py_compile.PyCompileError as e:
            die(f"payload {it['path']} does not compile: {e}")
say(f"payloads verified and compiled ({len(ITEMS)} files)")

# ── 4. write, all or nothing ─────────────────────────────────────────
written = []


def restore():
    for p, old in reversed(written):
        try:
            bak = p + ".bak-" + FENCE
            if old is None:
                os.remove(p)
            elif os.path.exists(bak):
                shutil.copy2(bak, p)                 # bytes + mode back (also for a deleted file)
            else:
                open(p, "wb").write(old)
            if os.path.exists(bak):
                os.remove(bak)
        except Exception as e:
            say(f"  !! could not restore {p}: {e}")


try:
    for it, p, cur, build in plan:
        _mode = os.stat(p).st_mode if cur is not None else None
        if cur is not None:
            shutil.copy2(p, p + ".bak-" + FENCE)            # keeps the mode for --rollback
        if it["new"] is None:                # a deletion: backed up above, then removed
            os.remove(p)
            written.append((p, cur))
            say(f"  deleted {os.path.relpath(p, repo)}{'  (build copy)' if build else ''}")
            continue
        t = p + ".tmp-" + FENCE
        os.makedirs(os.path.dirname(p), exist_ok=True)   # a new file may need a new folder
        open(t, "wb").write(blobs[it["path"]])
        if _mode is not None:
            os.chmod(t, _mode)
        os.replace(t, p)
        if it.get("exec"):
            os.chmod(p, 0o755)
        written.append((p, cur))
        say(f"  wrote {os.path.relpath(p, repo)}{'  (build copy)' if build else ''}")
except Exception as e:
    restore()
    die(f"write failed ({e!r}) — everything restored")
for s_ in skipped:
    say(f"  skipped stale build copy {s_} (the next build re-syncs it)")
refresh_master()

# ── 5. tests ─────────────────────────────────────────────────────────
backend = os.path.join(repo, "backend")
py = next((c for c in (os.path.join(backend, "venv", "bin", "python"), os.path.join(backend, ".venv", "bin", "python"),
                       os.path.join(repo, "venv", "bin", "python"), os.path.join(repo, ".venv", "bin", "python"))
           if os.path.exists(c)), sys.executable)
if "--skip-tests" in args:
    say("tests skipped (--skip-tests)")
else:
    say(f"running tests with {py}")
    env = dict(os.environ, PYTHONPATH=backend, SCALP_TEST_MODE="1")
    env["HOME"] = tempfile.mkdtemp(prefix="apply_home_")   # DEF-113: tests never get the real HOME (CL-22)
    failed, envmiss = [], []
    for where, t in TESTS:
        cwd = backend if where == "backend" else repo
        if not os.path.exists(os.path.join(cwd, t)):
            continue
        try:
            r = subprocess.run([py, t], cwd=cwd, env=env, capture_output=True, text=True, timeout=900)
            outp = (r.stdout or "") + (r.stderr or "")
        except subprocess.TimeoutExpired:
            r, outp = None, "timeout"
        # the project venv can lag requirements.txt (PyJWT): retry such a suite with this Python
        if (r is not None and r.returncode != 0 and "ModuleNotFoundError" in outp
                and "No module named 'app" not in outp and os.path.abspath(sys.executable) != os.path.abspath(py)):
            try:
                r = subprocess.run([sys.executable, t], cwd=cwd, env=env, capture_output=True, text=True, timeout=900)
                outp = (r.stdout or "") + (r.stderr or "")
            except subprocess.TimeoutExpired:
                r, outp = None, "timeout"
        last = (outp.strip().splitlines() or [""])[-1]
        if r is not None and r.returncode == 0:
            say(f"  ✓ {t}  {last}")
        elif "ModuleNotFoundError" in outp and "No module named 'app" not in outp:
            envmiss.append(t)
            say(f"  ? {t}  could not run here: {last}")
        else:
            failed.append(t)
            say(f"  ✗ {t}\n" + "\n".join("      " + l for l in outp.strip().splitlines()[-25:]))
    if failed:
        restore()
        refresh_master()
        die("tests failed: " + ", ".join(failed) + " — every file restored")
    if envmiss:
        say("  note: some suites need the backend's Python packages; re-run them with that Python")

# ── 5b. JSX parse gate (esbuild from frontend/node_modules, if installed) ──
_esb = os.path.join(repo, "frontend", "node_modules", ".bin", "esbuild")
if os.path.exists(_esb) and "--skip-tests" not in args:
    bad = []
    for it in ITEMS:
        if it["new"] is not None and it["path"].startswith("frontend/src/") and it["path"].endswith((".jsx", ".js")):
            r = subprocess.run([_esb, os.path.join(repo, it["path"]), "--loader:.js=jsx", "--loader:.jsx=jsx",
                                "--log-level=error"], capture_output=True, text=True)
            if r.returncode != 0:
                bad.append(it["path"] + ": " + (r.stderr or "").strip()[:300])
    if bad:
        restore()
        refresh_master()
        die("JSX does not parse — every file restored:\n  " + "\n  ".join(bad))
    say("  ✓ esbuild parsed the changed frontend files")
else:
    say("  (esbuild not installed — the build will compile the frontend)")

shutil.rmtree(tmp, ignore_errors=True)
say(f"\n✓ {FENCE} applied ({len(written)} file(s)).")
say("  Next: commit; nothing to deploy or release (docs only).")
say("  Undo: python3 apply_vps_onboarding_design.py --rollback")
