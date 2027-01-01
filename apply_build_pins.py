#!/usr/bin/env python3
# apply_build_pins.py - fence BUILD_PINS_20270101 (TD-440, DEF-430, DEF-431).
# A build no longer depends on what came out that day: every Python package has one fixed version in backend/requirements.txt (also the
# indirect ones, for Mac ARM, Mac Intel, Windows and Linux/VPS), every build checks that, desktop/build-scalp.sh starts the packed backend
# once before it goes on, and npm installs exactly what the lock files say.
# Run: python3 apply_build_pins.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import base64, hashlib, os, shutil, signal, subprocess, sys, tempfile, zlib
FENCE = 'BUILD_PINS_20270101'
PARENTS = {'backend/requirements.txt': 'ATTRS_PIN_20270101', 'desktop/build-scalp.sh': 'ATTRS_PIN_20270101', 'scripts/test_build_pins.py': 'ATTRS_PIN_20270101'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_build_pins.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['scripts/test_build_pins.py']
GENERATORS = [['scripts/gen_repo_map.py'], ['scripts/regression/master_suite.py', 'refresh']]
GONE = {}

EDITS = {'.github/workflows/build-release.yml': [('          targets: aarch64-apple-darwin,x86_64-apple-darwin\n'
                                          '\n'
                                          '      - name: Install create-dmg\n'
                                          '        run: brew install create-dmg\n'
                                          '\n'
                                          '      - name: Sync Frontend Source\n'
                                          '        run: |\n'
                                          '          mkdir -p desktop/src-tauri/frontend\n'
                                          "          rsync -av --exclude='node_modules' \\\n"
                                          "                    --exclude='build' \\\n"
                                          "                    --exclude='.git' \\\n"
                                          "                    --exclude='.env' \\\n"
                                          "                    --exclude='*.log' \\\n"
                                          '                    frontend/ desktop/src-tauri/frontend/\n'
                                          '          echo "Frontend synced to desktop/src-tauri/frontend/"\n'
                                          '\n'
                                          '      - name: Build Frontend\n'
                                          '        run: |\n'
                                          '          cd desktop/src-tauri/frontend\n'
                                          '          npm install\n'
                                          '          npm run build\n'
                                          '          echo "Frontend built at desktop/src-tauri/frontend/build/"\n'
                                          '          ls -la build/\n'
                                          '\n'
                                          '      - name: Copy Frontend for Tauri\n'
                                          '        run: |\n'
                                          '          mkdir -p desktop/frontend/build\n'
                                          '          cp -r desktop/src-tauri/frontend/build/* desktop/frontend/build/\n'
                                          '          echo "Frontend copied to desktop/frontend/build/"\n'
                                          '          ls -la desktop/frontend/build/\n'
                                          '\n'
                                          '      - name: Sync Backend Source\n'
                                          '        run: |\n'
                                          '          mkdir -p desktop/src-tauri/backend\n'
                                          "          rsync -av --exclude='__pycache__' \\\n"
                                          "                    --exclude='*.pyc' \\\n"
                                          "                    --exclude='.pytest_cache' \\\n"
                                          "                    --exclude='venv' \\\n"
                                          "                    --exclude='dist' \\\n",
                                          '          targets: aarch64-apple-darwin,x86_64-apple-darwin\n'
                                          '\n'
                                          '      - name: Install create-dmg\n'
                                          '        run: brew install create-dmg\n'
                                          '\n'
                                          '      - name: Sync Frontend Source\n'
                                          '        run: |\n'
                                          '          mkdir -p desktop/src-tauri/frontend\n'
                                          "          rsync -av --exclude='node_modules' \\\n"
                                          "                    --exclude='build' \\\n"
                                          "                    --exclude='.git' \\\n"
                                          "                    --exclude='.env' \\\n"
                                          "                    --exclude='*.log' \\\n"
                                          '                    frontend/ desktop/src-tauri/frontend/\n'
                                          '          echo "Frontend synced to desktop/src-tauri/frontend/"\n'
                                          '\n'
                                          '      - name: Build Frontend\n'
                                          '        run: |\n'
                                          '          cd desktop/src-tauri/frontend\n'
                                          '          npm ci --no-audit --no-fund\n'
                                          '          npm run build\n'
                                          '          echo "Frontend built at desktop/src-tauri/frontend/build/"\n'
                                          '          ls -la build/\n'
                                          '\n'
                                          '      - name: Copy Frontend for Tauri\n'
                                          '        run: |\n'
                                          '          mkdir -p desktop/frontend/build\n'
                                          '          cp -r desktop/src-tauri/frontend/build/* desktop/frontend/build/\n'
                                          '          echo "Frontend copied to desktop/frontend/build/"\n'
                                          '          ls -la desktop/frontend/build/\n'
                                          '\n'
                                          '      - name: Sync Backend Source\n'
                                          '        run: |\n'
                                          '          mkdir -p desktop/src-tauri/backend\n'
                                          "          rsync -av --exclude='__pycache__' \\\n"
                                          "                    --exclude='*.pyc' \\\n"
                                          "                    --exclude='.pytest_cache' \\\n"
                                          "                    --exclude='venv' \\\n"
                                          "                    --exclude='dist' \\\n"),
                                         ('          cd desktop/src-tauri/backend\n'
                                          '          pip install -r requirements.txt\n'
                                          '          pip install pyinstaller==6.3.0\n'
                                          '          pyinstaller scalp-backend.spec --clean --noconfirm\n'
                                          '\n'
                                          '          # ONEDIR: PyInstaller emits dist/scalp-backend/ (a directory:\n',
                                          '          cd desktop/src-tauri/backend\n'
                                          '          pip install -r requirements.txt\n'
                                          '          pip install pyinstaller==6.3.0\n'
                                          '          python ../../../scripts/check_build_pins.py   # BUILD_PINS_20270101 (TD-440): no package may be just the '
                                          'newest of the day\n'
                                          '          pyinstaller scalp-backend.spec --clean --noconfirm\n'
                                          '\n'
                                          '          # ONEDIR: PyInstaller emits dist/scalp-backend/ (a directory:\n'),
                                         ('        run: |\n          cd desktop\n          npm install\n\n      - name: Build Tauri App (ARM only)\n',
                                          '        run: |\n'
                                          '          cd desktop\n'
                                          '          npm ci --no-audit --no-fund\n'
                                          '\n'
                                          '      - name: Build Tauri App (ARM only)\n'),
                                         ('          targets: x86_64-apple-darwin\n'
                                          '\n'
                                          '      - name: Install create-dmg\n'
                                          '        run: brew install create-dmg\n'
                                          '\n'
                                          '      - name: Sync Frontend Source\n'
                                          '        run: |\n'
                                          '          mkdir -p desktop/src-tauri/frontend\n'
                                          "          rsync -av --exclude='node_modules' \\\n"
                                          "                    --exclude='build' \\\n"
                                          "                    --exclude='.git' \\\n"
                                          "                    --exclude='.env' \\\n"
                                          "                    --exclude='*.log' \\\n"
                                          '                    frontend/ desktop/src-tauri/frontend/\n'
                                          '          echo "Frontend synced to desktop/src-tauri/frontend/"\n'
                                          '\n'
                                          '      - name: Build Frontend\n'
                                          '        run: |\n'
                                          '          cd desktop/src-tauri/frontend\n'
                                          '          npm install\n'
                                          '          npm run build\n'
                                          '          echo "Frontend built at desktop/src-tauri/frontend/build/"\n'
                                          '          ls -la build/\n'
                                          '\n'
                                          '      - name: Copy Frontend for Tauri\n'
                                          '        run: |\n'
                                          '          mkdir -p desktop/frontend/build\n'
                                          '          cp -r desktop/src-tauri/frontend/build/* desktop/frontend/build/\n'
                                          '          echo "Frontend copied to desktop/frontend/build/"\n'
                                          '          ls -la desktop/frontend/build/\n'
                                          '\n'
                                          '      - name: Sync Backend Source\n'
                                          '        run: |\n'
                                          '          mkdir -p desktop/src-tauri/backend\n'
                                          "          rsync -av --exclude='__pycache__' \\\n"
                                          "                    --exclude='*.pyc' \\\n"
                                          "                    --exclude='.pytest_cache' \\\n"
                                          "                    --exclude='venv' \\\n"
                                          "                    --exclude='venv-x86' \\\n",
                                          '          targets: x86_64-apple-darwin\n'
                                          '\n'
                                          '      - name: Install create-dmg\n'
                                          '        run: brew install create-dmg\n'
                                          '\n'
                                          '      - name: Sync Frontend Source\n'
                                          '        run: |\n'
                                          '          mkdir -p desktop/src-tauri/frontend\n'
                                          "          rsync -av --exclude='node_modules' \\\n"
                                          "                    --exclude='build' \\\n"
                                          "                    --exclude='.git' \\\n"
                                          "                    --exclude='.env' \\\n"
                                          "                    --exclude='*.log' \\\n"
                                          '                    frontend/ desktop/src-tauri/frontend/\n'
                                          '          echo "Frontend synced to desktop/src-tauri/frontend/"\n'
                                          '\n'
                                          '      - name: Build Frontend\n'
                                          '        run: |\n'
                                          '          cd desktop/src-tauri/frontend\n'
                                          '          npm ci --no-audit --no-fund\n'
                                          '          npm run build\n'
                                          '          echo "Frontend built at desktop/src-tauri/frontend/build/"\n'
                                          '          ls -la build/\n'
                                          '\n'
                                          '      - name: Copy Frontend for Tauri\n'
                                          '        run: |\n'
                                          '          mkdir -p desktop/frontend/build\n'
                                          '          cp -r desktop/src-tauri/frontend/build/* desktop/frontend/build/\n'
                                          '          echo "Frontend copied to desktop/frontend/build/"\n'
                                          '          ls -la desktop/frontend/build/\n'
                                          '\n'
                                          '      - name: Sync Backend Source\n'
                                          '        run: |\n'
                                          '          mkdir -p desktop/src-tauri/backend\n'
                                          "          rsync -av --exclude='__pycache__' \\\n"
                                          "                    --exclude='*.pyc' \\\n"
                                          "                    --exclude='.pytest_cache' \\\n"
                                          "                    --exclude='venv' \\\n"
                                          "                    --exclude='venv-x86' \\\n"),
                                         ('          cd desktop/src-tauri/backend\n'
                                          '          pip install -r requirements.txt\n'
                                          '          pip install pyinstaller==6.3.0\n'
                                          '          pyinstaller scalp-backend.spec --clean --noconfirm\n'
                                          '\n'
                                          '          # ONEDIR: copy dist/scalp-backend/ CONTENTS into backend/ so the\n',
                                          '          cd desktop/src-tauri/backend\n'
                                          '          pip install -r requirements.txt\n'
                                          '          pip install pyinstaller==6.3.0\n'
                                          '          python ../../../scripts/check_build_pins.py   # BUILD_PINS_20270101 (TD-440): no package may be just the '
                                          'newest of the day\n'
                                          '          pyinstaller scalp-backend.spec --clean --noconfirm\n'
                                          '\n'
                                          '          # ONEDIR: copy dist/scalp-backend/ CONTENTS into backend/ so the\n'),
                                         ('        run: |\n          cd desktop\n          npm install\n\n      - name: Build Tauri App (Intel x86_64)\n',
                                          '        run: |\n'
                                          '          cd desktop\n'
                                          '          npm ci --no-audit --no-fund\n'
                                          '\n'
                                          '      - name: Build Tauri App (Intel x86_64)\n'),
                                         ('        run: |\n          cd desktop/src-tauri/frontend\n          npm install\n          npm run build\n\n',
                                          '        run: |\n'
                                          '          cd desktop/src-tauri/frontend\n'
                                          '          npm ci --no-audit --no-fund\n'
                                          '          npm run build\n'
                                          '\n'),
                                         ('          cd desktop/src-tauri/backend\n'
                                          '          pip install -r requirements.txt\n'
                                          '          pip install pyinstaller==6.3.0\n'
                                          '          pyinstaller scalp-backend.spec --clean --noconfirm\n'
                                          '\n'
                                          '          # ONEDIR: PyInstaller emits dist/scalp-backend/ (directory:\n',
                                          '          cd desktop/src-tauri/backend\n'
                                          '          pip install -r requirements.txt\n'
                                          '          pip install pyinstaller==6.3.0\n'
                                          '          python ../../../scripts/check_build_pins.py   # BUILD_PINS_20270101 (TD-440): no package may be just the '
                                          'newest of the day\n'
                                          '          pyinstaller scalp-backend.spec --clean --noconfirm\n'
                                          '\n'
                                          '          # ONEDIR: PyInstaller emits dist/scalp-backend/ (directory:\n'),
                                         ('        run: |\n          cd desktop\n          npm install\n\n      - name: Build Tauri App\n',
                                          '        run: |\n          cd desktop\n          npm ci --no-audit --no-fund\n\n      - name: Build Tauri App\n'),
                                         ('          cd frontend\n          npm install\n          npm run build\n',
                                          '          cd frontend\n          npm ci --no-audit --no-fund\n          npm run build\n'),
                                         ('          "$T/venv/bin/python" -m pip install -q -r "$D/backend/requirements.txt"\n          cd "$D"\n',
                                          '          "$T/venv/bin/python" -m pip install -q -r "$D/backend/requirements.txt"\n'
                                          '          "$T/venv/bin/python" scripts/check_build_pins.py   # BUILD_PINS_20270101 (TD-440)\n'
                                          '          cd "$D"\n'),
                                         ('          python -m pip install -q cryptography\n',
                                          '          python -m pip install -q "$(grep \'^cryptography==\' backend/requirements.txt)"   # BUILD_PINS_20270101: '
                                          "the app's own version\n")],
 'backend/requirements.txt': [('fastapi==0.110.0\n',
                               '# ── BUILD_PINS_20270101 ── (TD-440, DEF-430) Every package has ONE fixed version, also those that come in indirectly (the '
                               'block at the\n'
                               '# end), so that a build does not depend on what came out that day. Versions of the good builds of 1 Jan 2027. To raise one: '
                               'change it here,\n'
                               '# run `python3 scripts/check_build_pins.py --wheels`, then build the app; the build checks the list and starts the packed '
                               'backend once.\n'
                               '# The VPS installs from this file too and makes a new environment only when THIS file changes: keep everything in here, no '
                               'second file.\n'
                               '# Ready wheels only: a package built from source takes the newest build tools of the day.\n'
                               '--only-binary :all:\n'
                               '\n'
                               'fastapi==0.110.0\n'),
                              ('apscheduler>=3.10.4\n', 'apscheduler==3.11.4\n'),
                              ('paramiko>=3.0.0\n', 'paramiko==5.1.0\n'),
                              ('PyJWT>=2.8,<3.0\n', 'PyJWT==2.15.1\n'),
                              ('jaraco.text\n'
                               'jaraco.functools\n'
                               'jaraco.context\n'
                               'jaraco.collections\n'
                               'platformdirs\n'
                               'more-itertools\n'
                               'packaging\n'
                               'setuptools<81\n'
                               'pyotp',
                               'jaraco.text==4.3.0\n'
                               'jaraco.functools==4.6.0\n'
                               'jaraco.context==6.1.2\n'
                               'jaraco.collections==5.2.1\n'
                               'platformdirs==4.12.4\n'
                               'more-itertools==11.1.0\n'
                               'packaging==26.4\n'
                               'setuptools<81   # no fixed version: it comes with Python itself and pip leaves it as it is\n'
                               'pyotp==2.12.5\n'
                               '\n'
                               '# ── indirect packages (BUILD_PINS_20270101): what the ones above bring along ──\n'
                               'altgraph==0.17.5\n'
                               'annotated-doc==0.0.6\n'
                               'anyio==4.16.0\n'
                               'autobahn==19.11.2\n'
                               'automat==25.4.16\n'
                               'backports-tarfile==1.2.0\n'
                               '# bcrypt: 5.1.0 has no wheel for the Intel Mac (DEF-431), same trap as cryptography above\n'
                               'bcrypt==5.0.0\n'
                               'certifi==2026.11.20\n'
                               'cffi==2.1.1\n'
                               'charset-normalizer==3.5.3\n'
                               'click==8.5.1\n'
                               'colorama==0.4.6 ; sys_platform == "win32"\n'
                               'constantly==23.10.4\n'
                               'contourpy==1.3.2\n'
                               'cycler==0.12.1\n'
                               'exceptiongroup==1.3.2\n'
                               'fonttools==4.65.0\n'
                               'h11==0.16.0\n'
                               'httpcore==1.0.9\n'
                               'httptools==0.9.0\n'
                               'hyperlink==21.0.0\n'
                               'idna==3.22\n'
                               'incremental==24.11.0\n'
                               'invoke==3.0.4\n'
                               'kiwisolver==1.5.1\n'
                               'macholib==1.16.4 ; sys_platform == "darwin"\n'
                               'markdown-it-py==4.4.0\n'
                               'mdurl==0.1.2\n'
                               'pefile==2024.8.26 ; sys_platform == "win32"\n'
                               'pillow==12.3.0\n'
                               'pyasn1==0.6.5\n'
                               'pyasn1-modules==0.4.2\n'
                               'pycparser==3.11\n'
                               'pygments==2.21.1\n'
                               'pyinstaller-hooks-contrib==2026.11\n'
                               'pynacl==1.6.2\n'
                               'pyopenssl==25.1.0\n'
                               'pyparsing==3.3.4\n'
                               'python-dateutil==3.0.0\n'
                               'pytz==2026.6\n'
                               'pywin32==312 ; sys_platform == "win32"\n'
                               'pywin32-ctypes==0.2.3 ; sys_platform == "win32"\n'
                               'pyyaml==6.0.5\n'
                               'requests==2.34.2\n'
                               'rich==15.0.0\n'
                               'service-identity==24.2.0\n'
                               'shellingham==1.5.4\n'
                               'six==1.17.0\n'
                               'starlette==0.36.3\n'
                               'tomli==2.5.0\n'
                               'twisted==26.10.0\n'
                               'txaio==25.9.2\n'
                               'typer==0.28.0\n'
                               'typer-slim==0.24.0\n'
                               'typing-extensions==4.16.0\n'
                               'tzdata==2026.6\n'
                               'tzlocal==5.4.5\n'
                               'urllib3==2.8.1\n'
                               'uvloop==0.24.0 ; sys_platform != "win32"\n'
                               'watchfiles==1.3.0\n'
                               'zope-interface==8.6\n')],
 'desktop/build-scalp-intel.sh': [('log "Installing desktop dependencies..."\nnpm install\nsuccess "Desktop dependencies installed"\n',
                                   'log "Installing desktop dependencies..."\n'
                                   'npm ci --prefer-offline --no-audit --no-fund   # ── BUILD_PINS_20270101 ── (TD-440) as in build-scalp.sh\n'
                                   'success "Desktop dependencies installed"\n'),
                                  ('  npm install\n', '  npm ci --prefer-offline --no-audit --no-fund\n'),
                                  ('arch -x86_64 python3 -m pip install --no-cache-dir pyinstaller==6.3.0\n\n',
                                   'arch -x86_64 python3 -m pip install --no-cache-dir pyinstaller==6.3.0\n'
                                   '# ── BUILD_PINS_20270101 ── (TD-440) nothing in this build may be just the newest version of the day\n'
                                   'arch -x86_64 python3 "$PROJECT_ROOT/scripts/check_build_pins.py" || error "PACKAGES NOT FIXED: put the versions into '
                                   'backend/requirements.txt (see its first lines)"\n'
                                   '\n')],
 'desktop/build-scalp.sh': [('# --- Step 3: Install desktop dependencies ---\n'
                             'log "Installing desktop dependencies..."\n'
                             'npm install\n'
                             'success "Desktop dependencies installed"\n',
                             '# --- Step 3: Install desktop dependencies ---\n'
                             '# ── BUILD_PINS_20270101 ── (TD-440) npm ci: exactly what package-lock.json says, and it stops when the lock does not fit '
                             'package.json.\n'
                             "# Packages already in npm's cache are taken from there; the audit asks npm's server about all of them and adds nothing to a "
                             'build.\n'
                             'log "Installing desktop dependencies..."\n'
                             'npm ci --prefer-offline --no-audit --no-fund\n'
                             'success "Desktop dependencies installed"\n'),
                            ('    npm install\n', '    npm ci --prefer-offline --no-audit --no-fund\n'),
                            ('  pip install -q pyinstaller==6.3.0\n\n',
                             '  pip install -q pyinstaller==6.3.0\n'
                             '  # ── BUILD_PINS_20270101 ── (TD-440) nothing in this build may be just the newest version of the day\n'
                             '  python3 "$PROJECT_ROOT/scripts/check_build_pins.py" || error "PACKAGES NOT FIXED: put the versions into '
                             'backend/requirements.txt (see its first lines)"\n'
                             '\n'),
                            ('\n  # Copy onedir contents into backend root (launcher at ./scalp-backend,\n',
                             '\n'
                             '  # ── START TEST ── BUILD_PINS_20270101 (TD-440, DEF-430) ─────────────────\n'
                             '  # The gates above read the package; only a start shows that it runs. Empty home folder, own port: the app in use is not '
                             'touched.\n'
                             '  log "START TEST: starting the packed backend once (up to 3 minutes)..."\n'
                             '  bash "$PROJECT_ROOT/scripts/start_test.sh" "$BACKEND_DEST/dist/scalp-backend/scalp-backend" || error "START TEST FAILED: the '
                             'packed backend does not start (see its log above)"\n'
                             '  success "START TEST passed: the packed backend starts and answers"\n'
                             '\n'
                             '  # Copy onedir contents into backend root (launcher at ./scalp-backend,\n'),
                            ('echo "   Gates:     compileall ✓  TOC ✓  shipped-archive ✓  bundle-md5 ✓"\n',
                             'echo "   Gates:     compileall ✓  TOC ✓  shipped-archive ✓  start test ✓  bundle-md5 ✓"\n')],
 'scripts/test_build_pins.py': [('── ATTRS_PIN_20270101 ── (DEF-430) Packages the packed app cannot start without, whatever is newest on the day of a build.\n'
                                 'Run: python3 scripts/run_suites.py scripts/test_build_pins.py\n',
                                 '── ATTRS_PIN_20270101 ── (DEF-430) Packages the packed app cannot start without, whatever is newest on the day of a build.\n'
                                 '── BUILD_PINS_20270101 ── (TD-440, DEF-431) Every package has one fixed version, the check that every build makes of it, and '
                                 'the start test.\n'
                                 'Run: python3 scripts/run_suites.py scripts/test_build_pins.py\n'),
                                ('"""\nimport os\n', '"""\nimport json\nimport os\n'),
                                ('import re\nimport sys\n\n',
                                 'import re\n'
                                 'import socket\n'
                                 'import subprocess\n'
                                 'import sys\n'
                                 'import tempfile\n'
                                 'import threading\n'
                                 'from concurrent.futures import ThreadPoolExecutor\n'
                                 'from importlib import metadata\n'
                                 '\n'),
                                ('print(f"{2 - len(FAILS)} passed, {len(FAILS)} failed")\n',
                                 '\n'
                                 '# ── BUILD_PINS_20270101 ── the list and its check\n'
                                 'sys.path.insert(0, os.path.join(ROOT, "scripts"))\n'
                                 'import check_build_pins as cbp  # noqa: E402\n'
                                 '\n'
                                 'text = read("backend/requirements.txt")\n'
                                 'reqs = cbp.read_list(text)\n'
                                 'loose = [str(x) for x in reqs if cbp.version(x) is None]\n'
                                 'check("TC-BUILD-0003", "every package has one fixed version (setuptools comes with Python), none is there twice, and pip '
                                 'takes ready wheels only",\n'
                                 '      loose == ["setuptools<81"] and len({cbp.key(x.name) for x in reqs}) == len(reqs) and len(reqs) > 80 and '
                                 '"\\n--only-binary :all:\\n" in text, loose)\n'
                                 '\n'
                                 '\n'
                                 'class Dist:\n'
                                 '    def __init__(self, version, *requires):\n'
                                 '        self.version, self.requires = version, list(requires)\n'
                                 '\n'
                                 '\n'
                                 'def faults(lines, **there):\n'
                                 '    def dist(name):\n'
                                 '        if cbp.key(name) not in there:\n'
                                 '            raise metadata.PackageNotFoundError(name)\n'
                                 '        return there[cbp.key(name)]\n'
                                 '    return cbp.installed_faults(cbp.read_list(lines), dist)[0]\n'
                                 '\n'
                                 '\n'
                                 'got = faults("kite==5.0\\n", kite=Dist("5.0", "twisted"), twisted=Dist("26.10", "attrs>=22", "setuptools"), '
                                 'attrs=Dist("26.2"), setuptools=Dist("65.5"))\n'
                                 'check("TC-BUILD-0004", "a package that only came along with another one, without a fixed version, is named with the one that '
                                 'needs it",\n'
                                 '      got == ["attrs 26.2 has no fixed version (needed by twisted)", "twisted 26.10 has no fixed version (needed by kite)"], '
                                 'got)\n'
                                 'ALL = "web[fast]==1.0  # note\\n# a comment\\n--only-binary :all:\\nLoop_X==2.0\\nattrs==26.1\\nwinonly==1.0 ; sys_platform '
                                 '== \'nowhere\'\\n"\n'
                                 'WEB = Dist("1.0", "loop.x ; extra == \'fast\'", "attrs", "typing ; extra == \'other\'", "old ; python_version < \'3\'")\n'
                                 'good = faults(ALL, web=WEB, attrs=Dist("26.1"), something=Dist("9"), **{"loop-x": Dist("2.0")})\n'
                                 'bad = faults(ALL, web=WEB, attrs=Dist("26.2"))\n'
                                 'check("TC-BUILD-0005", "the right versions pass, whatever else this Python holds; another version and a missing package are '
                                 'named, those of an extra too",\n'
                                 '      good == [] and len(bad) == 2 and bad[0] == "attrs is 26.2, the list says 26.1" and bad[1].startswith("loop-x is not '
                                 'installed"), (good, bad))\n'
                                 '\n'
                                 'arm_only = [f"bcrypt-5.1.0-cp39-abi3-{x}.whl" for x in ("macosx_11_0_arm64", "win_amd64", "manylinux_2_28_x86_64")]\n'
                                 'everywhere = ["x-1-cp39-abi3-macosx_10_12_universal2.whl", "x-1-cp310-cp310-win_amd64.whl", '
                                 '"x-1-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"]\n'
                                 'new_only = [x.replace("cp39-abi3", "cp311-abi3").replace("cp310-cp310", "cp311-cp311") for x in everywhere]\n'
                                 'one, no_win = cbp.read_list("x==1\\ny==1 ; sys_platform != \'win32\'\\n")\n'
                                 'gaps = [cbp.wheel_gaps(one, x) for x in (arm_only, everywhere, ["x-1-py3-none-any.whl"], ["x-1.tar.gz"], new_only)]\n'
                                 'check("TC-BUILD-0006", "a version without a ready wheel for the Intel Mac is named for that platform only; a source package '
                                 'or wheels for a newer Python only, for all four",\n'
                                 '      gaps == [["Mac Intel"], [], [], list(cbp.PLATFORMS), list(cbp.PLATFORMS)] and cbp.wheel_gaps(no_win, [x for x in '
                                 'everywhere if "win" not in x]) == [], gaps)\n'
                                 '\n'
                                 '# ── the start test, with made-up backends\n'
                                 'FAKE = """#!%s\n'
                                 'import http.server, json, os, signal, sys, time\n'
                                 'mode = os.path.basename(sys.argv[0])\n'
                                 'out = os.path.dirname(os.path.abspath(sys.argv[0]))\n'
                                 'open(out + "/seen", "w").write(json.dumps({"pid": os.getpid(), "env": dict(os.environ), "home": '
                                 'os.listdir(os.environ["HOME"])}))\n'
                                 'if mode == "broken":\n'
                                 '    sys.exit("No module named \'attr.validators\'")\n'
                                 'if mode == "silent":\n'
                                 '    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n'
                                 '    time.sleep(120)\n'
                                 'class H(http.server.BaseHTTPRequestHandler):\n'
                                 '    def do_GET(self):\n'
                                 '        self.send_response(200 if self.path == "/health" else 404); self.end_headers(); '
                                 'self.wfile.write(b\'{"status":"ok"}\')\n'
                                 '    def log_message(self, *a): pass\n'
                                 'http.server.HTTPServer(("127.0.0.1", int(os.environ["SCALP_PORT"])), H).serve_forever()\n'
                                 '""" % sys.executable\n'
                                 '\n'
                                 '\n'
                                 'def gone(pid):\n'
                                 '    try:\n'
                                 '        os.kill(pid, 0)\n'
                                 '    except ProcessLookupError:\n'
                                 '        return True\n'
                                 '    return False\n'
                                 '\n'
                                 '\n'
                                 'def start(mode, limit="30", busy=False):\n'
                                 '    with tempfile.TemporaryDirectory(prefix="scalp_pins_test_") as d, socket.socket() as s:\n'
                                 '        s.bind(("127.0.0.1", 0))\n'
                                 '        port = s.getsockname()[1]\n'
                                 '        if busy:\n'
                                 '            s.listen(1)\n'
                                 '            threading.Thread(target=lambda: s.accept(), daemon=True).start()\n'
                                 '        else:\n'
                                 '            s.close()\n'
                                 '        os.makedirs(d + "/t")\n'
                                 '        with open(f"{d}/{mode}", "w") as f:\n'
                                 '            f.write(FAKE)\n'
                                 '        os.chmod(f"{d}/{mode}", 0o755)\n'
                                 '        env = dict(os.environ, START_TEST_PORT=str(port), TMPDIR=d + "/t", SCALP_APP_HOME="/real/data", '
                                 'DB_PATH="/real/app.db")\n'
                                 '        p = subprocess.run(["bash", os.path.join(ROOT, "scripts", "start_test.sh"), f"{d}/{mode}", limit], env=env, '
                                 'capture_output=True, text=True, timeout=60)\n'
                                 '        seen = json.load(open(d + "/seen")) if os.path.exists(d + "/seen") else None\n'
                                 '        return p.returncode, p.stdout + p.stderr, seen, port, os.listdir(d + "/t")\n'
                                 '\n'
                                 '\n'
                                 'with ThreadPoolExecutor(4) as ex:\n'
                                 '    ok, broken, silent, busy = [f.result() for f in (ex.submit(start, "ok"), ex.submit(start, "broken"), ex.submit(start, '
                                 '"silent", "3"), ex.submit(start, "ok", "30", True))]\n'
                                 'env = (ok[2] or {}).get("env", {})\n'
                                 'check("TC-BUILD-0007", "a backend that answers passes: empty home folder, own port, dead addresses for licence and Fleet, '
                                 'none of the shell\'s paths; then it is stopped and its folder removed",\n'
                                 '      ok[0] == 0 and ok[2]["home"] == [] and env["HOME"] != os.environ.get("HOME") and env["SCALP_PORT"] == str(ok[3]) and '
                                 'env["SCALP_LICENSE_SERVER"] == env["SCALP_MONITOR_URL"] == "http://127.0.0.1:9"\n'
                                 '      and not {"SCALP_APP_HOME", "DB_PATH"} & set(env) and gone(ok[2]["pid"]) and ok[4] == [], ok)\n'
                                 'check("TC-BUILD-0008", "a backend that stops at its start fails at once, and its last words are shown",\n'
                                 '      broken[0] == 1 and "stopped by itself" in broken[1] and "No module named \'attr.validators\'" in broken[1] and '
                                 'broken[4] == [], broken)\n'
                                 'check("TC-BUILD-0009", "a backend that never answers fails after the time given and is stopped, also when it does not listen '
                                 'to the first request",\n'
                                 '      silent[0] == 1 and "within 3 seconds" in silent[1] and gone(silent[2]["pid"]) and silent[4] == [], silent)\n'
                                 'check("TC-BUILD-0010", "when another program listens on the port the test fails and starts nothing",\n'
                                 '      busy[0] == 1 and "in use" in busy[1] and busy[2] is None, busy)\n'
                                 '\n'
                                 '# ── every build uses them\n'
                                 'mac, flow = read("desktop/build-scalp.sh"), read(".github/workflows/build-release.yml")\n'
                                 'order = [mac.find(x) for x in ("pip install -q -r requirements.txt", "scripts/check_build_pins.py\\" || error", "pyinstaller '
                                 'scalp-backend.spec",\n'
                                 '                               "scripts/start_test.sh\\" \\"$BACKEND_DEST/dist/scalp-backend/scalp-backend\\" || error", "cp '
                                 '-R dist/scalp-backend/. ./", "npm run tauri build")]\n'
                                 'jobs = {m: flow.split(f"\\n  {m}:\\n", 1)[1].split("\\n  build-", 1)[0] for m in ("build-macos", "build-macos-intel", '
                                 '"build-windows", "build-linux")}\n'
                                 'check("TC-BUILD-0011", "the Mac build checks the packages before it packs and starts the packed backend before it goes on, '
                                 'and stops at a fault; all four release jobs check the packages",\n'
                                 '      -1 not in order and order == sorted(order) and all(0 < j.find("-r ") < j.find("scripts/check_build_pins.py") for j in '
                                 'jobs.values()), (order, [k for k, j in jobs.items() if "check_build_pins" not in j]))\n'
                                 '\n'
                                 'npm = [p for p in (".github/workflows/build-release.yml", "desktop/build-scalp.sh", "desktop/build-scalp-intel.sh") if '
                                 're.search(r"^\\s*npm install", read(p), re.M) or "npm ci" not in read(p)]\n'
                                 'locks = []\n'
                                 'for d in ("frontend", "desktop"):\n'
                                 '    pkg, lock = json.loads(read(d + "/package.json")), json.loads(read(d + "/package-lock.json"))["packages"]\n'
                                 '    if any(pkg.get(k, {}) != lock[""].get(k, {}) for k in ("dependencies", "devDependencies")) or [k for k, v in '
                                 'lock.items() if k and not v.get("integrity")]:\n'
                                 '        locks.append(d)\n'
                                 '    clis = {k.rsplit("/", 1)[1] for k in lock if "@tauri-apps/cli-" in k}\n'
                                 '    if not {"cli-darwin-arm64", "cli-darwin-x64", "cli-win32-x64-msvc", "cli-linux-x64-gnu"} <= clis:\n'
                                 '        locks.append(d + " lacks a platform")\n'
                                 'check("TC-BUILD-0012", "the builds install exactly the npm packages of the lock files, which fit package.json and hold the '
                                 'parts of all platforms", npm == [] and locks == [], (npm, locks))\n'
                                 'total = len(set(re.findall(r\'check\\("(TC-BUILD-\\d+)"\', read("scripts/test_build_pins.py"))))\n'
                                 'print(f"{total - len(FAILS)} passed, {len(FAILS)} failed")\n')]}
NEW = {     # path: (hash, may be run, packed text); the files stand in plain text in the repo
    'scripts/check_build_pins.py': ('b4dc3e689630987f', False, (
     'c-oa%?T*_v7X9z1V3i*$H6G2_GtG9rYb?4*f)0?RK{7?L@EQUw(PP!Jq>$9uu4AANu}`>9vgclkw(Oa<sWBK){J1>#^4t&V*;kj1(U-Hlyj10bsJC`emDjx>2zvkf@2~h1|N8Ov&CBHd?Yoc3@M`$itHISkv_s+D%Zr<vtG;;o>h;CV^`S9{'
     '#N9%PTBb{RuZ*bX!s1=lwUAn&T^U84GfYrrcB$2;Cf91EN^4@fv3*fimY0-jt&H^oGP#X=J>gLblj^*-<}zKVbeYVWyvUL|FHKx;Mdv5yR%ub^wZNE_MbQ`Q+%8z;dluz4U=bss9+cjC_y_2vQkm%sS(u9Ydg9Oi@-l;#Dby(y1my-jEWOB~'
     'qbxIzPi1aIS^*>`ugX}wVoVHB=%&P48-JlGE-uy!r3wQGGc~Vp0$S!KFYkr)@<(DJNhEr-lG#@93W3SqLf7%&3c#U0bvLkQAuYyN=AVDw5}`Cp1MGDkSNa|{omCC(y~@kRs)*^Auj)!$@w2H)->!^rY2{nS6o=;aFy82*$Y(JT3;gNLb+r;{'
     'Ri=&BAXz+bY@<QUcJ|$Zlzv}T#jA}<8(V3&!VN=^pSV(1X41-D&+6@n_2!9=DzIqWrLtf3;n>$xn^e_S-15jPtt&nH5`#U1aoU3*>XNni3|bExF}r6P2<Q~yaqANL*4qxmypEFxcw438FNfQEbNlg5jA3~!vWxiVDlbF-0ydX&rGE2W&I~=n'
     'B$?-hN|Gpw`XXqZK0x!_?}MoK)9u~&$@_obegDHdY`Y5pn`Rnio7&=l481WqgZ+tp;7155X|+<$xm#<&7^;}}o*n2q5+NA~TuFRazh%3XupWCI9E=2N6~*EWIJp^#d(a>i!}$7}zW8z0l(rGWVSIJNeoJ9W$G!J&zPo$<!-uyY2|AlTcq>!!'
     '-G{dUwhc0=*LevAbg+_XWj0CppX_;*;9n9-y?Sx;xhZq<NLdV{AnG4Q+?Ey^|Dll0w=a?tDW7v%c$D=MVo<d<ED2(+hb#!KM6R+IH-~wwG|wuy<+dxg{1y&A50M7w-_7S_n1qw7i@!}jPX@!OYhB~<%`}P<hlix@d%a$!=3=R~A(13<-lK7@'
     'y2K+k%`DWx<RXcu&*_XW@Q)|PMFr!AQ7eEvHKBkRTD7sQ7{G!zk43nNO<m+R48*e_np{m|V-Xj_h$GpCqbgRpNxUeGqArk0hy3BDv&`*~&+*0wj{JnZtkl*J-NG<<=1@n`v_;y6)(|XjVIr(ixJUT+gK%q-Oi>lb(ihn79fm3X(E?Me6l$@$'
     '5EIjTKF^gt0ZqN6tCtCsg(^epj>LE@1`OHHs%oVrLL7|*<8i=)!Pf!nls}e+#Gx2etJWb$C3D#n)(|it&wz34<6}&3I-fNb5{}BR$+tM|`7}p9#sIPk<|PF4icE1xi+|?>M?fnJN=nk6r(;^f{fyHtAij0|MO9?RTaq^#i;3nV)ubrlCR^!v'
     'CG`>&0+y1VbO^pLRu8ghq*Wn~mE^2tY00~Z$2xXQKAv=RlujG&UHD})^@UNY><e3E6#<!2hYb-CC!s!u#mmPr@l<9DV}XduvPOsO3n{ZLL{o2ES77~NXo>C);zK{Q50`yP5WlFB;6UMx)zU-}QvrxaC)pi2)FK2NiyxX2%Pb3jOU`k#L(25O'
     '45%`u_8F`;Ngmkr-le&Bm3>_`W#-c6i702|7`%WD!+Ee<?&&xkr9Ig~q70s}(r&ihBP#yBZm`bMdqpQNo$icD#EJMGS}!Bdq0yt7=qZG|%zN3M>#wpB^Lzt@-uM0hu`1f#C(Eh$3dZ!}zHED7?I7qMOHm`Y7-|LYJDU;{Kan|BvJN|;67KIy'
     '2}ABPnMRMS^yvvVLq-WdJ#w{Oz~n*tQG3UJMSJc7MA)xAv-Z(rC7JoHis7feSe^!VgX%_QA@S3hgX$5Al)EMG0tP3Z_IsaixHL%aWzB&O9EanX(|CTUgb%gZX%)?v3ut{fRVvojRf9_2)$_S^)rPCo3@W=+b?zwbC5X$P&Q&P#v8}D{5me@r'
     '(Z$Ww=RhQ*$;I_(%F0pTcHrqS<}qyKGFK3<7e&y9H@;aw(0Vd-%ht54-2m(8z}O$cpx$0n#=~Q9MUAwkMnuONt|x;j=NCE4uU&>gik~+{v641jAkkwsDi*A>QG4@2LZ1L^B>sVnbrpT_rGij0q&4Szr+UnJxSQB(o>=!`eH>Sxi#-l<hoUXc'
     'ty-BdIwvk?-X~IodWyN-x)KDY<~}+V>FWn)OSV$E4V=i>D5+r}LdUi_Xh$b=C@pY(O6c~~sV&Znd|%C{N?Vi+PhTqB?UC+ae>tSh%H2t+>TF|DD<Xx4%)j=6!P};G1HRxA7N?-RRSDpcZzU8>;i+LNiFD&u2Dk>E`=X1KV~^9ayjS6M$E6=7'
     '3-*T7Yh8?2R5K;Q*}~e|j4m(zm698mJ31puE&Iz|w;J1D(yfxnm#-B3bvzjMMGJTgjX+5w^yB#Axip^yq!dXGI^IP>QLV}hg}@{LI1@~#=Sl4qKe+TW;w(=njjBwjE^pD*p7~1R>LvC4Lu(~A2&+$bw7yVfT4lJ?jf2L{FTM>}iFv0ypmJy2'
     'sh{UDwf$L;b3-`saT5412Ep{v`ll+WWBqefm*G9WSciib3`}iCXHH>I<r`n@s!dEO#`C<-TXp=%#cvLI!OoQr`|<dA$kBcz0`Xjc8X&L}-nvN35E1Sq5-P!`Zy~4=%2b82e>|Ybm6Rml{F?}grkLmM!`&3o7cz>T3SMk9jFR1c!Ii{S&8^ze'
     '@4}!ke742W&L}DGtBOh~%4BRN09(ihb)JRXx0_?K;+t;6MYCGDOu_{P$0kr=bY^YT+SujE^8cuCizT4%d}m*?j+dU_`Sj;;n2u}InzBQZWL26ZQSZzfhlfzY7d40Kd~qN!N~gAQ>s{|WaQT-$l#RrW4A>S1dnYG!DPo8E%ztWO#<cWfew+#E'
     'Ocgt_hOeJmxP$ZcSMYCiB?*x@NjM=S33+>x1Wpem6;wUQYa9dUjm~E>K(>r}{|Dcgy~z')),
    'scripts/start_test.sh': ('5f3ad1d33b19e8bf', True, (
     'c-oCs{cfX15dWX2m~d8trC_j=Q!cp9$rqE_s=s7Nd)4)XFsuVI2990FiE@$p5PiZvNoN*F(sR@_jtriUotfYKX7=5IvE_xaj8lW9x3Khiq`ZT_|N0aE;nVeKJn-hDspECb&Y9UZ+qFt_2m0x$c?<*lN<Td@n=r^22On}jShElh!bciH!Tcn-'
     '2QK_Ve1twMw{a3e;HPNFIj~z++{2A882D(-MVus%W}<XxVJaYV0v;4`F1R7(o?u+GP&)2kPcMh|0=_u*<!m}|zM_XiCLCe`SsF0d#UjGPfo*be4^g&Zu*#B<6*3~misJMJvK8P92OhB`Il?Cs0_7Yu=dwSZd;R&`8_p&+7W~PZ_uZlN77>Fa'
     'USp7Ki)AIu4=Jw5NQ0?R^$_~PZysYZkY|N})3cNF^W!Ql2+73{!-63itE{Mw3>c-(S#ewCN#d)7F#(e-jYU>;Vdux9^f4lgBcd*%mgTbY<voxxFR}m+#!TX{1@;|kOpEk>%6F__wXiLP<ejq+Q!OBjB{r2I#3_h)!@4pL>MP<!0g~(nBx>0%'
     'Z7B#E=v$@kN>6P(w5^X@?%yyA-s;?=s*FdIkxO13OK*QLQ8J$`q`-0e3)gdP$Mr~L=@LaWxL%BVY9vH%8AiKv)-v(awi;wqp`t3v7trrOZPYPU_zK^@!vnA&%0QKg0VQU^lMPix^<%vSBS4U{^n1ym*rsY1n8d9Mk1xyBf)L|qVO*p>^6W*('
     'rV59Lknh5#(a@05Y~KL8gfy)HM|?R_b(w|tz!J`gK9Zo4LnYmUY@1?-%BjOH$1Bj-9Sh*(rwi2x*{vah{23KPqM|mTb0L-KHc4bd(^r6yVWa~gf$iUNb}ShJyT}(vQ7%}@D|}XQ!Nm(uR<WW`-?YtI;M{>uuspbv`CzoLbVF?NM}r4`l6%jr'
     '@IK2w0%ATI^i)-$Xj&5<6aXv@o0#G$sH6TNm}}Y<x>?KiszNs?jrJ|1jz-6$+8P>X-=Ga0v)P3(`;U`}H%pxAHO?ANV-9BPJ-MXpIhua{dO!pP_N$;Ne%-#<fL^Rn=c>x1A__k*@wY#Z-16s9iT4qVrY^YlVxlOUHIk2f4BB+6d_%ZZMKZIN'
     'Vil#ULQ7wdfmU1ZSzmUlS33hOyq;R$6ju2~zqov(Zxu&+`g2cZsdw$PuH7sBg9?9O8Rh;Q&K$S*M8!&2O}C_FB^r+|?WtpXj=lI5M`~}f&nvshY&vph3y<di6(b7#a^Npy@#Uq0JBy$`Y{Q{sTH^r8YW5n{B2s=E{@zp5>}e8_9~eb0Y~qSs'
     'Qn;FfEDgD;?4mef*w%)oRR@3$uGwsYo={_@Irf@ZQWE*#P3D43;dvuh>zpMk@K*wJ+7DLe)2-<#*@n@AZGo{?9P|ym$B0-;4M(*f|HbeBJ6HP~gKmZ&F8>li{#MescD2A4FLS~rAfw0|tDc>5;@XNFxBUd%p^Zen{KX!?Cwfc=Fqqj6OlL00'
     '`vc=3uq|-+?l4PLgdbzor{)htQK~ul2b+e#q5')),
}

sha = lambda b: hashlib.sha256(b).hexdigest()[:16]
def body_of(rel):
    h, _, t = NEW[rel]; b = zlib.decompress(base64.b85decode(t))
    if sha(b) != h: die(f"the packed text of {rel} is damaged")
    return b
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def rd(p):
    with open(p, "rb") as f: return f.read()
def wr(p, b):
    with open(p, "wb") as f: f.write(b)
name = lambda p: os.path.relpath(p, repo)
def generate():
    for cmd in GENERATORS:
        g = os.path.join(repo, cmd[0])
        if os.path.exists(g):
            r = subprocess.run([sys.executable, g] + cmd[1:], cwd=repo, capture_output=True, text=True)
            if r.returncode: print(f"  !! {' '.join(cmd)} failed - pre-commit will refresh it")
def applied(cur, rel): return all(nw.encode() in cur for _, nw in EDITS[rel])
def tidy(d):
    while os.path.isdir(d) and d != repo:
        if [x for x in os.listdir(d) if x != "__pycache__"]: return
        shutil.rmtree(d, ignore_errors=True); d = os.path.dirname(d)
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        for p in copies(rel):
            if not os.path.exists(p): continue
            cur, bak = rd(p), p + ".bak-" + FENCE
            if not applied(cur, rel):
                if os.path.exists(bak): print("  not applied here, backup left:", name(bak))
                continue
            back = cur                     # take out exactly what was put in: a later edit elsewhere in the file stays
            for old, nw in reversed(EDITS[rel]): back = back.replace(nw.encode(), old.encode())
            wr(p, back); n += 1
            if os.path.exists(bak): os.remove(bak)
    for rel in NEW:
        body = body_of(rel)
        for p in copies(rel):
            if not os.path.exists(p): continue
            if rd(p) != body: print("  changed since apply, left as is:", name(p)); continue
            os.remove(p); n += 1; tidy(os.path.dirname(p))
    for rel in GONE:
        for p in copies(rel):
            bak = p + ".bak-" + FENCE
            if os.path.exists(bak) and not os.path.exists(p):
                os.makedirs(os.path.dirname(p), exist_ok=True); shutil.copy2(bak, p); os.remove(bak); n += 1
            elif not os.path.exists(p): print("  no backup, take it from git:", name(p))
    generate(); print(f"rolled back {n} file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if _pf in GONE and not os.path.exists(os.path.join(repo, _pf)): continue      # this change takes it out: it was applied before
    if not os.path.exists(os.path.join(repo, _pf)): die(f"{_pf} missing")
    if _fence.encode() not in rd(os.path.join(repo, _pf)): die(f"parent fence {_fence} missing in {_pf}")
plan, there = [], 0
for rel in EDITS:
    for p in copies(rel):
        if not os.path.exists(p): die(f"{name(p)} missing")
        cur = rd(p)
        if applied(cur, rel): there += 1; continue
        if FENCE.encode() in cur: die(f"{name(p)} carries {FENCE} but not this change: half applied or edited; --rollback first")
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old.encode()) != 1: die(f"{name(p)}: expected 1 match, found {new.count(old.encode())}: {old[:80]!r}")
            new = new.replace(old.encode(), nw.encode())
        plan.append((p, cur, new))
for rel in NEW:
    body = body_of(rel)
    for p in copies(rel):
        if os.path.exists(p) and rd(p) == body: there += 1; continue
        if os.path.exists(p): die(f"{name(p)} exists with other content")
        plan.append((p, None, body))
for rel, h in GONE.items():
    for p in copies(rel):
        if not os.path.exists(p): there += 1; continue
        if sha(rd(p)) != h: die(f"{name(p)} is to go, but it was changed since: look at it first")
        plan.append((p, rd(p), None))
if not plan: print(f"ok already applied ({there} files)"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [name(p) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
def _term(*_): raise KeyboardInterrupt   # a kill (SIGTERM) restores like Ctrl-C
signal.signal(signal.SIGTERM, _term)
done = []
def undo():
    for p, cur in reversed(done):
        bak = p + ".bak-" + FENCE
        if cur is None:
            if os.path.exists(p): os.remove(p)
            tidy(os.path.dirname(p))
        elif os.path.exists(bak): os.makedirs(os.path.dirname(p), exist_ok=True); shutil.copy2(bak, p); os.remove(bak)
        else: wr(p, cur)
    generate()
try:
    for p, cur, new in plan:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if cur is not None: shutil.copy2(p, p + ".bak-" + FENCE)
        done.append((p, cur))
        if new is None: os.remove(p); print("  removed", name(p)); continue
        wr(p, new); rel = name(p)
        if cur is None and NEW.get(rel, NEW.get(rel.replace("desktop/src-tauri/", "", 1), (0, False)))[1]: os.chmod(p, 0o755)
        print("  " + ("wrote" if cur is None else "patched"), rel)
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
for p, _, new in plan:
    if new is None: tidy(os.path.dirname(p)) if not [x for x in os.listdir(os.path.dirname(p)) if x != "__pycache__"] else None
generate()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="apply_home_"); env = dict(os.environ, HOME=home, TMPDIR=home)
    try:
        r = subprocess.run([sys.executable, rs] + TESTS, cwd=repo, env=env, capture_output=True, text=True)
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    print("  " + ((r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-300:]))
    if r.returncode or "No such file" in r.stdout:
        print(r.stdout[-3000:]); undo(); die("suites failed - restored")
print('ok BUILD_PINS_20270101 applied: every package of a build has a fixed version, and the Mac build starts the packed backend once.')
