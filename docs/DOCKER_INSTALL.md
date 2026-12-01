# Docker installation on this Windows host

Docker Desktop is installed on this host, but its engine cannot start because **WSL is not installed**. The symptoms are `failed to connect to the docker API at npipe:////./pipe/docker_engine` and the Docker Desktop dialog “WSL not installed”. Fix WSL first, then start Docker Desktop and reopen PowerShell so `PATH` is refreshed.

## Step 1 — install WSL2 (administrator PowerShell)

Open PowerShell with **Run as administrator**, then run:

```powershell
wsl --install
```

If WSL is installed but no Linux distribution exists, run:

```powershell
wsl --install -d Ubuntu
wsl --update
```

Reboot when asked. Then check:

```powershell
wsl --status
wsl -l -v
```

## Step 2 — install/start Docker Desktop

If Docker Desktop is not installed yet, use elevated PowerShell:

```powershell
winget install -e --id Docker.DockerDesktop --accept-package-agreements --accept-source-agreements
```

Or download it from <https://www.docker.com/products/docker-desktop/> and run the installer. After reboot, start Docker Desktop from the Start menu and leave it running until the whale icon is steady.

## Step 3 — verify from a **new** PowerShell window

```powershell
wsl -l -v
docker --version
docker compose version
docker info
docker run --rm hello-world
```

`docker info` must print server/engine information, not `Docker Desktop is unable to start`. If it still fails, open Docker Desktop, click the whale icon → **Troubleshoot** → **Restart**, or use **Reset to factory defaults** only as a last resort.

Then, in `C:\Policy_Guard_ops`:

```powershell
copy .env.example .env
docker compose up -d --build
curl http://localhost:8090/healthz
```

If port 8090 or 5432 is occupied, set `API_PORT` / `DB_PORT` in `.env` before startup.
