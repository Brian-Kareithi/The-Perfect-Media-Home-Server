<div align="center">

<h1><img src="docs/hero.webp" alt="The Perfect Media Home Server. Ask for a movie. It just appears in Jellyfin." width="100%"></h1>

[![License: MIT](https://img.shields.io/badge/license-MIT-0B6FA4?style=flat-square)](LICENSE)
![Self-hosted](https://img.shields.io/badge/self--hosted-yes-7A3CAE?style=flat-square)
![Docker Compose](https://img.shields.io/badge/docker-compose-0B6FA4?style=flat-square&logo=docker&logoColor=white)
![Platform: Linux](https://img.shields.io/badge/platform-linux-7A3CAE?style=flat-square&logo=linux&logoColor=white)

**[What it does](#what-it-does)** &nbsp;&nbsp;|&nbsp;&nbsp; **[The pages](#the-pages)** &nbsp;&nbsp;|&nbsp;&nbsp; **[Setup guide](#contents)** &nbsp;&nbsp;|&nbsp;&nbsp; **[Troubleshooting](#13-lessons-learned--troubleshooting)**

Built by [Brian Kareithi](https://github.com/Brian-Kareithi)

</div>

<br>

A hands-off home media server. Someone asks for a movie or a show, and a few minutes later it is in Jellyfin, ready to stream on the TV, a phone or a laptop, at home or away. Nobody touches a torrent, renames a file or moves a folder.

What makes it "perfect" is not the apps (everyone uses the same ones) but the **glue around them**.

<h2 align="center" id="what-it-does">What it does</h2>
<p align="center"><em>Four films, all running at the same time.</em></p>

<table>
<tr>
<td width="50%" valign="top">

<img src="docs/poster-fixes.webp" alt="It fixes itself. Broken downloads get swapped." width="100%">

- **Self-healing downloads.** A stalled or failed download is swapped for a different release, automatically.
- **Self-fixing imports.** Wrong episode, fake file, already-have-it: fixed automatically. What can't be fixed still gets a Discord message that says *exactly* what's wrong.
- **Fake-release blocking.** Malware posing as an episode, and "releases" of things that aren't out yet, are removed and blocklisted.
- **Auto-sorting.** Shows sort themselves into Anime, Cartoons and TV. No manual moving, ever.
- **Auto-cleanup.** Requests that are already fully available close themselves out.

</td>
<td width="50%" valign="top">

<img src="docs/poster-survives.webp" alt="It survives trouble. Power cuts, dead disks, restarts." width="100%">

- **Disk-loss protection.** A missing disk halts downloads instead of wrecking the library, and the pool recovers itself the moment the disk reappears.
- **Fast boot.** Jellyfin comes up first after a power cut. Everything else follows behind it, in waves.
- **Power-cut alert.** "Power is back", with how long it was out. It knows a power cut from a normal restart.

</td>
</tr>
<tr>
<td width="50%" valign="top">

<img src="docs/poster-informed.webp" alt="It keeps you informed. One message each morning." width="100%">

- **Daily health report.** One message every morning: all good, or exactly what is wrong. Silence means the server itself is down.
- **Task manager on the dashboard.** Click the CPU or RAM number to see which apps are using it, live. Click the temperature to see every CPU core.
- **A sky that follows the clock.** The dashboard sits on soft teal and blue that deepen through the day, turn lilac at sunset and go dark at night, when the cards turn dark too.
- **Fits your phone.** Every card on one screen, no scrolling: a big Jellyfin, smaller cards around it and the small tools as buttons at the bottom.

</td>
<td width="50%" valign="top">

<img src="docs/poster-extras.webp" alt="Optional extras. Sleep, speed, music, live TV." width="100%">

- **Night mode.** The server sleeps at night and wakes itself up in the morning. A web page lets you stay up longer or skip a night, and charts every sleep and power cut.
- **Internet outage log.** Records every drop, sends an alert when the connection is back, and makes a PDF per day to show your provider.
- **Speed test, Spotify Downloader, free Live TV.** Each switched on with a line or two in `.env`.
- **Terminal on your phone.** A shell (or Claude Code) in the browser, reachable only over your private Tailscale network.

</td>
</tr>
</table>

<h2 align="center" id="the-pages">The pages</h2>
<p align="center"><em>Each one is designed around the thing it does, on a PC or a phone.</em></p>

<p align="center"><img src="docs/dashboard.webp" alt="The Homepage dashboard: glass cards, each one showing what its app is doing" width="100%"></p>

<table>
<tr>
<td width="50%" valign="top"><a href="#night-sleep"><img src="docs/night-sleep.webp" alt="The Uptime page: a sky from morning to night, with the sun at the time now and the moon at bedtime"></a><br><strong>Night sleep and uptime</strong><br>The day as a sky. Drag the moon to change bedtime.</td>
<td width="50%" valign="top"><a href="#speedtest-internet-outages-and-spotify-downloader"><img src="docs/speedtest.webp" alt="The Speedtest page: ping, download and upload as three lanes, with past tests below"></a><br><strong>Speedtest</strong><br>Three lanes that fill as fast as your line, without your Wi-Fi in the way.</td>
</tr>
<tr>
<td width="50%" valign="top"><a href="#speedtest-internet-outages-and-spotify-downloader"><img src="docs/internet-outages.webp" alt="The Internet Outages page: a Wi-Fi symbol with one arc per day and a red mark for each drop"></a><br><strong>Internet Outages</strong><br>The Wi-Fi symbol is the chart: one arc per day, red where it dropped.</td>
<td width="50%" valign="top"><a href="#speedtest-internet-outages-and-spotify-downloader"><img src="docs/spotify-downloader.webp" alt="The Spotify Downloader page: a music player with a playlist downloading, song by song"></a><br><strong>Spotify Downloader</strong><br>A music player, except the songs end up in your library.</td>
</tr>
</table>

<p align="center"><sub>The numbers in these pictures are made up.</sub></p>

<h2 align="center" id="contents">Setup guide</h2>
<p align="center"><em>A story in three acts. Follow it top to bottom the first time. After that, jump to what you need.</em></p>

<table>
<tr><th align="left" width="33%">Act one: build it</th><th align="left" width="33%">Act two: set it up</th><th align="left" width="33%">Act three: live with it</th></tr>
<tr>
<td valign="top">

1. [How it fits together](#1-how-it-fits-together)
2. [Hardware](#2-hardware)
3. [Install the OS and Docker](#3-install-the-os-and-docker)
4. [Disks: pool them with mergerfs](#4-disks-pool-them-with-mergerfs)
5. [Get this repo and fill in `.env`](#5-get-this-repo-and-fill-in-env)

</td>
<td valign="top">

6. [Start the stack](#6-start-the-stack)
7. [Set up each app (in this order)](#7-set-up-each-app-in-this-order)
8. [Install the automation](#8-install-the-automation)
9. [Discord alerts](#9-discord-alerts)
10. [Dashboard and monitoring](#10-dashboard-and-monitoring)

</td>
<td valign="top">

11. [Watching from outside the house](#11-watching-from-outside-the-house)
12. [Optional extras](#12-optional-extras)
13. [Lessons learned / troubleshooting](#13-lessons-learned--troubleshooting)
14. [Day-to-day](#14-day-to-day)

</td>
</tr>
</table>

<h2 align="center" id="1-how-it-fits-together"><img src="docs/ticket-1.webp" alt="1." width="138"><br>How it fits together</h2>
<p align="center"><em>One request in, one stream out. Here is every scene in between.</em></p>

<p align="center"><img src="docs/flow.webp" alt="Seerr takes the request. Radarr (movies) or Sonarr (shows) picks a release. Prowlarr searches the sites. qBittorrent downloads it. It is linked into your library, and Jellyfin streams it." width="100%"></p>

1. **Seerr** is the request page. You or your family search for a title and press *Request*.
2. **Radarr** (movies) or **Sonarr** (shows) decides which release to get.
3. **Prowlarr** searches the indexers for them, with FlareSolverr's help where Cloudflare is in the way.
4. **qBittorrent** downloads it to `/data/Downloads`.
5. The file is **hardlinked** into Movies, TV, Anime, Cartoons or Music: instant, no extra space, and it keeps seeding.
6. **Jellyfin** streams it.

Around that sit the scripts (automation), Homepage (dashboard), Uptime Kuma (monitoring), Discord (alerts) and Tailscale (remote access).


| App | Port | Job |
|---|---|---|
| Jellyfin | 8096 | Your own Netflix: plays everything |
| Seerr | 5055 | Request page (search a title, press Request) |
| Sonarr | 8989 | TV: finds, grabs, renames, imports episodes |
| Radarr | 7878 | Same for movies |
| Lidarr | 8686 | Same for music (optional) |
| Prowlarr | 9696 | Manages indexers (torrent sites) for all the above |
| FlareSolverr | 8191 | Gets Prowlarr past Cloudflare "are you human" pages |
| qBittorrent | 8080 | The downloader |
| Homepage | 3000 | Dashboard with every app on one page |
| Uptime Kuma | 3001 | Pings everything, tells you when something is down |
| powerwatch | - | Notices power cuts and reports them once the power is back |
| Task manager | 8796 | Feeds the CPU, RAM and temperature popups on the dashboard (no page of its own) |
| Night sleep page | 8797 | Change tonight's sleep time, see uptime and power cuts (optional) |
| Speedtest | 8770 | Tests this server's internet speed and keeps the results (optional) |
| Internet Outages | 8099 | When the internet dropped and for how long (optional) |
| Spotify Downloader | 8795 | Paste a Spotify link, get the songs in your library (optional) |
| Web terminal | 7681 | A shell in the browser, tailnet only (optional) |

> [!NOTE]
> Only download what you have the right to. The automation works the same whatever your indexers are.

<p align="right"><sub><a href="#contents">Back to contents</a></sub></p>

<h2 align="center" id="2-hardware"><img src="docs/ticket-2.webp" alt="2." width="138"><br>Hardware</h2>
<p align="center"><em>Nothing fancy required. An old office PC does the job.</em></p>

Nothing special. The original runs on an old office PC:

- **CPU:** any Intel with Quick Sync (3rd gen i5 or newer) or a modern AMD with a GPU. Intel's built-in GPU transcodes video for phones and slow connections almost for free.
  - **Note:** older Intel chips (before ~7th gen) **can't hardware-decode HEVC/x265**. That's why this setup *prefers x264 releases* (see [7.4](#74-sonarr)). On a newer CPU you can drop that preference.
- **RAM:** 8 GB is plenty.
- **System disk:** an SSD for the OS, Docker and app configs (`APPDATA`) makes everything snappier. On a spinning disk it works, Jellyfin just takes longer to start after a reboot (that's what the staggered start fixes).
- **Media disks:** as many as you like, any sizes, mixed. They're pooled into one big folder.
- **Network:** wired Ethernet. A UPS is nice if power cuts are common.

<p align="right"><sub><a href="#contents">Back to contents</a></sub></p>

<h2 align="center" id="3-install-the-os-and-docker"><img src="docs/ticket-3.webp" alt="3." width="138"><br>Install the OS and Docker</h2>
<p align="center"><em>The boring part. Done once, never again.</em></p>

Ubuntu Server 24.04 LTS or newer (the original runs 26.04), or Debian 12. During install, enable OpenSSH.

```bash
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y curl git python3 mergerfs smartmontools ethtool

# Docker (official script) + let your user run docker without sudo
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
# log out and back in, then check:
docker run --rm hello-world
```

**Power cuts:** in the BIOS, set *Restore on AC power loss* to **On**, so the server starts by itself when the power returns. After an unclean shutdown Ubuntu may also wait 30 seconds at the boot menu. Skip that wait:

```bash
echo 'GRUB_RECORDFAIL_TIMEOUT=0' | sudo tee -a /etc/default/grub && sudo update-grub
```

**Firewall:** if you turn on `ufw`, Jellyfin needs its own rules. It runs on the host network, so even the other containers (Seerr, Homepage) count as outside traffic:

```bash
sudo ufw allow from 172.16.0.0/12 to any port 8096 proto tcp     # the other containers
sudo ufw allow from 192.168.1.0/24 to any port 8096 proto tcp    # your home network (use your own subnet)
sudo ufw allow from 192.168.1.0/24 to any port 8796 proto tcp    # CPU / RAM / temperature popups on the dashboard
sudo ufw allow in on tailscale0                                  # your tailnet (section 11)
```

Give the server a **fixed IP** (a DHCP reservation in your router is easiest) so the address never changes.

<p align="right"><sub><a href="#contents">Back to contents</a></sub></p>

<h2 align="center" id="4-disks-pool-them-with-mergerfs"><img src="docs/ticket-4.webp" alt="4." width="138"><br>Disks: pool them with mergerfs</h2>
<p align="center"><em>Many disks, one folder, zero juggling.</em></p>

mergerfs shows several disks as **one folder** (`/mnt/media`). Each file lives whole on one disk, so if a disk dies you only lose what was on that disk, and the others still read fine on their own.

### 4.1 Format and mount each media disk

> [!WARNING]
> This **erases** the disks. Check the names with `lsblk` first: don't format your system disk.

```bash
lsblk -o NAME,SIZE,MODEL,MOUNTPOINT
# for EACH media disk (example: /dev/sdb):
sudo parted /dev/sdb --script mklabel gpt mkpart primary ext4 0% 100%
sudo mkfs.ext4 -m 0 -L media1 /dev/sdb1       # -m 0: no space reserved for root on a data disk
sudo mkdir -p /mnt/disk1
sudo blkid /dev/sdb1                          # copy the UUID="..." value
```

### 4.2 `/etc/fstab`

Add one line per disk, then **one** mergerfs line (`sudo nano /etc/fstab`):

```fstab
UUID=xxxxxxxx-....-disk1  /mnt/disk1  ext4  defaults,noatime,nofail,x-systemd.device-timeout=30  0 2
UUID=xxxxxxxx-....-disk2  /mnt/disk2  ext4  defaults,noatime,nofail,x-systemd.device-timeout=30  0 2

/mnt/disk1:/mnt/disk2  /mnt/media  fuse.mergerfs  defaults,allow_other,category.create=mfs,minfreespace=20G,category.action=all,category.search=ff,moveonenospc=true,dropcacheonclose=true,nofail,x-systemd.device-timeout=30,x-systemd.requires-mounts-for=/mnt/disk1,x-systemd.requires-mounts-for=/mnt/disk2  0 0
```

Why these options:

| Option | Why |
|---|---|
| `nofail` | A dead disk doesn't stop the server from booting |
| `category.create=mfs` | New files go to the disk with the **most free space**. **Don't use `epmfs`** (the old default) — with it, a hardlink from Downloads into the library fails across disks, and Sonarr/Radarr silently **copy** instead. That doubles the space every download takes. |
| `minfreespace=20G` | Stop writing to a disk when it's down to 20 GB |
| `moveonenospc=true` | If a disk fills up mid-write, move the file to another disk instead of failing |
| `x-systemd.requires-mounts-for` | Only mount the pool once every disk is mounted |

```bash
sudo mkdir -p /mnt/media
sudo systemctl daemon-reload && sudo mount -a
df -h /mnt/media            # should show the total of all disks
```

> [!CAUTION]
> **Removing a disk:** copy its files to the others first (`rsync -aHAX`, the `H` keeps hardlinks), then take it out of the mergerfs line **and** remove its `x-systemd.requires-mounts-for` **and** its own fstab line. If you forget one, the pool won't mount and the guard keeps the downloads stopped.

Adding a disk later: format it, add its fstab line, add `:/mnt/diskN` to the mergerfs line and a matching `x-systemd.requires-mounts-for`, then reboot.

### 4.3 Folder layout

```bash
sudo mkdir -p /mnt/media/{Movies,TV,Anime,Cartoons,Music,Downloads/{complete,incomplete}}
sudo chown -R $USER:$USER /mnt/media/
sudo mkdir -p /opt/appdata && sudo chown $USER:$USER /opt/appdata
```

Inside the containers `/mnt/media` is always called **`/data`**:

```
/data
├── Downloads/
│   ├── incomplete/      qBittorrent works here
│   └── complete/        finished torrents (keep seeding from here)
├── Movies/              Radarr's library      ─┐
├── TV/                  Sonarr's library       │ hardlinks to the files in
├── Anime/               Sonarr (auto-sorted)   │ Downloads/complete: same
├── Cartoons/            Sonarr (auto-sorted)   │ data, no extra space
└── Music/               Lidarr's library      ─┘
```

> [!IMPORTANT]
> **Why one shared `/data`:** a hardlink only works inside one filesystem that the app can see as a whole. qBittorrent, Sonarr and Radarr all mount the *same* folder at the *same* path. Then an import is an instant hardlink, not a 40 GB copy, and you never need "remote path mappings".

<p align="right"><sub><a href="#contents">Back to contents</a></sub></p>

<h2 align="center" id="5-get-this-repo-and-fill-in-env"><img src="docs/ticket-5.webp" alt="5." width="138"><br>Get this repo and fill in <code>.env</code></h2>
<p align="center"><em>Five minutes of typing. Then it's hands-off.</em></p>

```bash
cd ~
git clone https://github.com/Brian-Kareithi/The-Perfect-Media-Home-Server.git media-server
cd media-server
cp .env.example .env
nano .env
mkdir -p ~/.local/state/media-server/{power,night-sleep,speedtest,outages,spotify}     # = STATE_DIR. Do this before starting the stack
```

Fill in at least `PUID`, `PGID` (from `id`), `TZ`, `RENDER_GID` / `VIDEO_GID` (from `getent group render video`), `APPDATA`, `MEDIA_POOL`, `STATE_DIR` (replace `YOUR_USER`) and `SYSTEM_DISK` (from `lsblk`). The API keys and the Discord webhook come later, once the apps are running.

> [!TIP]
> `.env` is git-ignored: your keys never end up on GitHub.

<p align="right"><sub><a href="#contents">Back to contents</a></sub></p>

<h2 align="center" id="6-start-the-stack"><img src="docs/ticket-6.webp" alt="6." width="138"><br>Start the stack</h2>
<p align="center"><em>One command. Eleven containers.</em></p>

```bash
cd ~/media-server
docker compose up -d
docker compose ps          # everything should be "running"
```

Open `http://SERVER-IP:PORT` for each app (ports in the [table above](#1-how-it-fits-together)).

<p align="right"><sub><a href="#contents">Back to contents</a></sub></p>

<h2 align="center" id="7-set-up-each-app-in-this-order"><img src="docs/ticket-7.webp" alt="7." width="138"><br>Set up each app (in this order)</h2>
<p align="center"><em>The only real manual work in this whole project.</em></p>

Inside Docker the apps talk to each other **by container name** (`http://sonarr:8989`, `http://qbittorrent:8080` ...). Jellyfin runs on the host network, so the others reach it at `http://host.docker.internal:8096`.

### 7.1 qBittorrent (`:8080`)

1. First login: user `admin`, temporary password from `docker logs qbittorrent 2>&1 | grep -i password`. Set a real password under **Tools → Options → Web UI**.
2. **Web UI** tab, Authentication:
   - [x] *Bypass authentication for clients on localhost*
   - [x] *Bypass authentication for clients in whitelisted IP subnets*: `172.16.0.0/12`. That's Docker's internal network, so Sonarr/Radarr and the scripts get in without a password. Your phone or laptop still needs it.
3. **Downloads** tab:
   - Default Save Path: `/data/Downloads/complete`
   - [x] Keep incomplete torrents in: `/data/Downloads/incomplete`
4. **Speed** tab: all limits `0` (unlimited). Optionally use the alternative-speed schedule if downloads slow your evening streaming.
5. **BitTorrent** tab: untick *Torrent Queueing* (otherwise it only downloads 3-5 at a time) and leave seeding limits off.
6. **Connection**: listening port `6881`. Forward TCP+UDP 6881 to the server in your router for better speeds (optional).

The categories `tv`, `movies` and `music` are created by Sonarr, Radarr and Lidarr themselves.

### 7.2 Prowlarr (`:9696`) + FlareSolverr

1. Set a login (Forms).
2. **Settings → Indexers → Indexer Proxies → + → FlareSolverr**: Tags `flaresolverr`, Host `http://flaresolverr:8191`.
3. **Settings → Apps → +**, once for each of Sonarr, Radarr and Lidarr:
   - Prowlarr Server `http://prowlarr:9696`
   - Sonarr Server `http://sonarr:8989` (Radarr `http://radarr:7878`, Lidarr `http://lidarr:8686`)
   - API Key: from that app's **Settings → General**
   - Sync Level: *Full Sync*
4. **Settings → Apps → Sync Profiles → Standard**: Minimum Seeders `5`. Dead torrents with 0-2 seeds are never grabbed in the first place.
5. **Indexers → Add Indexer**: add the public indexers that work in your country, plus an anime one (e.g. Nyaa) if you watch anime. If an indexer fails with a Cloudflare error, edit it and add the tag `flaresolverr`.
   - Test each one. Remove any that keep failing or are very slow: one slow indexer slows *every* search.
   - **Set priorities** (edit the indexer → show advanced → *Indexer Priority*, 1-50, **lowest wins**). It decides between releases of equal quality and score. Specialised sites (YTS, Nyaa, SubsPlease) around 10, general ones at the default 25, sites that keep giving you fakes at 45. After a few weeks, adjust by which indexers' grabs actually import (**Activity → History** in Sonarr/Radarr).
   - Prowlarr pushes them to Sonarr/Radarr by itself (Full Sync).

### 7.3 Common settings for Sonarr **and** Radarr

Do this in both (`:8989` and `:7878`):

1. **Settings → General**: set a login (Forms). Note the **API Key** and put it in `.env` (`SONARR_API_KEY` / `RADARR_API_KEY`).
2. **Settings → Media Management** (click *Show Advanced*):
   - [x] Rename Episodes / Rename Movies
   - [x] *Use Hardlinks instead of Copy* — the important one
   - Root Folders: Sonarr `/data/TV`, `/data/Anime`, `/data/Cartoons`. Radarr: `/data/Movies`.
3. **Settings → Download Clients → + → qBittorrent**: Host `qbittorrent`, Port `8080`, Category `tv` (Sonarr) / `movies` (Radarr). Test → Save. No remote path mapping is needed thanks to the shared `/data`.
4. **Settings → Profiles**: to keep things hands-off, **don't use size limits** (they cause more failed grabs than they save) and leave *Upgrades Allowed* off. Otherwise Sonarr keeps replacing files you already have.

#### Fail dangerous downloads

**Settings → Indexers** → open each indexer → show advanced → **Fail Downloads**: tick *Executables* and *Potentially Dangerous*. A download containing a program is then treated as failed and replaced, instead of waiting for you. Programs hidden inside a zip are caught by the scripts in [section 8](#8-install-the-automation).

#### Custom formats (the "taste" of the server)

**Settings → Custom Formats → +**. Each one has a *Release Title* condition with this regex:

| Name | Release Title regex | Score |
|---|---|---|
| Prefer x264 | `\b[xh][ .]?264\b\|\bAVC\b` | **+100** |
| Avoid x265/HEVC | `\b[xh][ .]?265\b\|\bHEVC\b` | **-100** |
| Avoid AV1 | `\bAV1\b` | **-100** |
| Block unwanted language (example: Russian dubs) | conditions (any one): *Language* = Russian; *Release Title* `\b(RUS\|Russian\|MVO\|DVO\|AVO)\b`; *Release Title* `[Ѐ-ӿ]` (Cyrillic letters) | **-20000** |

Then in **every quality profile**: set those scores, and set *Minimum Custom Format Score* to **-10000**.
- x264 wins when there's a choice (old Intel GPUs play it without transcoding on the CPU).
- x265 is still grabbed when it's the only option (-100 > -10000), so nothing fails.
- Anything with the -20000 format is **never** grabbed.

#### The "Any" profile

The stuck-download script ([section 8](#8-install-the-automation)) moves a show or movie that keeps failing to the **Any** profile, so the re-search accepts whatever is actually seeded. In **Radarr**, reorder *Any* so it doesn't prefer 4K remuxes. Drag it into this order, best first:
`Bluray-1080p, WEB 1080p, HDTV-1080p > 720p > SD > Remux-1080p > 2160p > CAM/TS` and set the cutoff to `Bluray-1080p`.

### 7.4 Sonarr

- Anime: when adding an anime show pick **Series Type: Anime** and root folder `/data/Anime` (Seerr does this by itself, see below).
- Cartoons and anime that land in `/data/TV` are moved by the `media-sort` script, so you don't have to think about it.

### 7.5 Lidarr (optional, `:8686`)

Root folder `/data/Music`, download client qBittorrent with category `music`. **Settings → Media Management**: enable *Rename Tracks*. Without it, albums stay in messy torrent-named folders. A good format:
`{Album Title} ({Release Year})/{Artist Name} - {Album Title} - {track:00} - {Track Title}`

### 7.6 Jellyfin (`:8096`)

1. Run the setup wizard and create your admin user.
2. Add libraries (**Dashboard → Libraries → Add Media Library**):

   | Name | Content type | Folder |
   |---|---|---|
   | Movies | Movies | `/data/Movies` |
   | Shows | Shows | `/data/TV` |
   | Anime | Shows | `/data/Anime` |
   | Cartoons | Shows | `/data/Cartoons` |
   | Music | Music | `/data/Music` |

3. **Dashboard → Playback → Transcoding**:
   - Hardware acceleration: **Video Acceleration API (VAAPI)** (Intel/AMD), device `/dev/dri/renderD128`
   - Tick only the codecs your GPU can decode (old Intel: H264, MPEG2, VC1. Newer: also HEVC, VP9).
   - [x] *Enable hardware encoding*
4. **Dashboard → Networking**: *LAN networks* = your home subnet (e.g. `192.168.1.0/24`). Everyone else counts as remote, and the *Remote client bitrate limit* (**Dashboard → Playback → Streaming**, e.g. 6 Mbps) stops one remote viewer from eating your upload.
5. **Dashboard → API Keys → +**: name it `homepage`, put it in `.env` as `JELLYFIN_API_KEY`.
6. Users: create one per person. Untick *Allow media deletion* for everyone except you.

### 7.7 Seerr (`:5055`)

1. Choose **Jellyfin**, URL `http://host.docker.internal:8096`, sign in with your Jellyfin admin.
2. Sync libraries and tick Movies / Shows / Anime / Cartoons.
3. **Settings → Services**:
   - **Radarr**: Hostname `radarr`, port `7878`, API key, Quality profile *HD-1080p*, Root folder `/data/Movies`; set as default server.
   - **Sonarr**: Hostname `sonarr`, port `8989`, Root folder `/data/TV`, **Anime root folder `/data/Anime`**; enable Season folders and set as default server.
4. **Settings → Users**: Default permissions → enable *Auto-Approve* (Movies + Series). Requests go straight to Sonarr/Radarr, nobody waits for you to click "approve". Also import your Jellyfin users and give them *Auto-Approve*.
5. **Settings → General → API Key** → put it in `.env` as `SEERR_API_KEY`.

Now try it: request a movie in Seerr and watch it go Radarr → qBittorrent → Jellyfin.

<p align="right"><sub><a href="#contents">Back to contents</a></sub></p>

<h2 align="center" id="8-install-the-automation"><img src="docs/ticket-8.webp" alt="8." width="138"><br>Install the automation</h2>
<p align="center"><em>This is the part that makes it "perfect."</em></p>

```bash
cd ~/media-server
./scripts/install.sh
sudo loginctl enable-linger $USER      # if install.sh tells you to
```

It installs six cron jobs (seven with [Live TV](#free-live-tv)), the startup service, the task manager service and the daily health check. Everything below logs to `STATE_DIR` and posts to Discord. Every script checks the disks first ([`pool-ok`](scripts/pool-ok)) and does nothing if one is missing. Most take `--dry-run`, to show what they *would* do.

| Script | When | What it does |
|---|---|---|
| [`stuck-torrent-replacer.py`](scripts/stuck-torrent-replacer.py) | hourly | A download with **no progress for 5 h** (`STUCK_HOURS`) or in an error state, or that is really a **program posing as a video** (bare or in a zip), is removed and **blocklisted** through Sonarr/Radarr/Lidarr. They immediately grab a *different* release, and the item moves to the *Any* profile so a seeded release is accepted. Torrents you added by hand are never deleted, you just get one alert. Extra flags: `--hours=N`, `--dead-only` (only torrents with 0 seeds and 0 speed). |
| [`arr-interaction-alert.py`](scripts/arr-interaction-alert.py) | every 10 min | Reads the Sonarr/Radarr queue for downloads that can't import, and **fixes what it can**: fake/broken releases (no audio, sample, RAR, no video, program in a zip) → *Any* profile + remove + blocklist + search again. Wrong episode grabbed → remove + blocklist + search the right one. Already in the library → drop from queue (keeps seeding) + search anything missing. Title still "TBA" → wait quietly. Everything else → a **detailed** Discord message: show + episodes, release, the reason for each file, what it means and what to click. `--no-fix` to only alert. |
| [`unreleased-guard.py`](scripts/unreleased-guard.py) | every 10 min | Anything "available" before it is out is a fake. **Movies** without a digital/disc release yet: downloads and files are removed + blocklisted, and the movie is paused (tag `awaiting-release`) until the real release date, then searched automatically. **Episodes** airing more than 12 h from now: the download is removed + blocklisted. |
| [`media-sort.py`](scripts/media-sort.py) | hourly | Moves shows from TV into **Anime** (type anime / genre Anime / Japanese animation) or **Cartoons** (genre Animation). It renames on each disk (instant, hardlinks survive) and updates Sonarr's path. |
| [`seerr-cancel-available.py`](scripts/seerr-cancel-available.py) | hourly | Closes Seerr requests whose movie or seasons are already fully on disk, so the request list stays clean. |
| [`arr-missing-search.sh`](scripts/arr-missing-search.sh) | daily 09:00 | "Search all missing" in Sonarr and Radarr, for releases that appeared after the first search. |
| [`staggered-start.sh`](scripts/staggered-start.sh) | at boot (service) | Starts **Jellyfin first**, waits until it answers, then starts the rest in waves whenever the system disk is quiet. Afterwards it keeps running as a **crash watchdog** and a **disk guard**: a media disk vanishes → downloads stop + Discord alert. It comes back → [`pool-recover.sh`](scripts/pool-recover.sh) restarts the apps, rechecks torrents and rescans the library. |
| [`daily-health.py`](scripts/daily-health.py) | daily 09:30 | Checks that every app answers, no container is stopped or crash-looping, each job above ran without errors, and that disks, memory and temperature are fine. Posts **one** message either way. It only reports, it never changes anything. `--dry-run` prints the report. |
| [`taskman.py`](scripts/taskman.py) | always (service) | Works out how much CPU and RAM each app uses, and how warm each CPU core is, for the dashboard popups. Read only: it can't stop anything, and it gives app and program names only, never command lines. Anyone on your network can read those numbers on port 8796. |

`powerwatch` ([source](scripts/powerwatch.py)) needs no install, it is part of the stack. It saves a heartbeat every 30 seconds, and after a boot it works out whether the server was shut down normally or lost power. The outages are also logged to `STATE_DIR/power/power-outages.csv`, which the night sleep page turns into a chart.

Check on them:

```bash
crontab -l                                           # the jobs
systemctl --user status staggered-start taskman      # the services
systemctl --user list-timers daily-health.timer      # the next health check
./scripts/daily-health.py --dry-run                  # check everything right now
journalctl --user -u staggered-start -f              # its log
ls ~/.local/state/media-server/                      # script logs + state
./scripts/stuck-torrent-replacer.py --dry-run        # what would it replace right now?
```

<p align="right"><sub><a href="#contents">Back to contents</a></sub></p>

<h2 align="center" id="9-discord-alerts"><img src="docs/ticket-9.webp" alt="9." width="138"><br>Discord alerts</h2>
<p align="center"><em>Pinged only when it's actually worth your attention.</em></p>

1. In Discord: your server → **Server Settings → Integrations → Webhooks → New Webhook** → choose a channel → **Copy Webhook URL**.
2. Put it in `.env` as `DISCORD_WEBHOOK_URL=...` and run `docker compose up -d` once (for `powerwatch`). The scripts use it from now on. Test it:

   ```bash
   ./scripts/discord_card.py "[ok] It works. Alerts from the server will look like this."
   ```
3. In the apps (**Settings → Connect → + → Discord**, paste the same URL). Keep them short so you actually read them:
   - **Sonarr**: enable *On Import Complete* and *On Health Issue*. Leave off *On Manual Interaction Required* (the script does this much better) and *On Grab / Upgrade / Rename*. Import fields: *Quality*, *Size*.
   - **Radarr**: enable *On File Import* and *On Health Issue*. Leave the same notifications off.
   - **Prowlarr**: enable *On Health Issue* only.
   - **Uptime Kuma**: add the webhook as a notification, *message format: minimalist*.

Every alert from the scripts is a small card with an icon, a colour and the logo of the app it is about ([`discord_card.py`](scripts/discord_card.py)). What you'll see:

| Card | Text |
|---|---|
| Replacing stuck/failed downloads with a different release | Some Show (3) |
| Sonarr: fixed automatically | Some Show S02E05: download was the wrong episode, removed + blocklisted, searching for the right one. |
| Sonarr: Waiting for manual import | The episode, the release, *why* it is stuck, what that means and what to click |
| Media disk missing (not mounted: /mnt/disk2) | Downloads stopped until it is back. Check the drive and its cable. |
| Power is back | Went out ~14:10, back 16:25, down for 2h 15m |
| Daily check: all good | 11/11 apps responding · 6/6 automatic jobs OK · Media storage 61% full |

Each alert is sent with a plain line of text and an emoji, so phone notifications are easy to read. The line is removed about 5 seconds later, so the channel shows only the card. The icons are linked from this repo on GitHub, not attached. To use your own, change `ICONS` in the script to a public address.

> [!TIP]
> **Want to know while the power is still out?** A server without power can't send anything, so something outside the house has to notice. Create a free check on [healthchecks.io](https://healthchecks.io), connect it to Discord there, and put its ping URL in `.env` as `HC_PING_URL`. If you use night sleep, set the check's schedule to your waking hours.

<p align="right"><sub><a href="#contents">Back to contents</a></sub></p>

<h2 align="center" id="10-dashboard-and-monitoring"><img src="docs/ticket-10.webp" alt="10." width="138"><br>Dashboard and monitoring</h2>
<p align="center"><em>Everything, at a glance.</em></p>

### Homepage (`:3000`)

```bash
cp homepage/*.yaml homepage/custom.css homepage/custom.js "$(grep ^APPDATA= .env | cut -d= -f2)/homepage/"
docker compose up -d homepage
```

The cards use the API keys from `.env` (`{{HOMEPAGE_VAR_...}}` in [`homepage/services.yaml`](homepage/services.yaml)), so no keys are written in config files. [`custom.css`](homepage/custom.css) and [`custom.js`](homepage/custom.js) are the "Ice Glass" look: clear cards over a sky that **changes through the day**. It is white in the early morning, orange around midday, peach at sunset and black at night, when the cards turn dark too. It uses the clock of the device you are looking at; to change the hours or colours, edit `DAY_SKY`, `DAY_START` and `DAY_END` in `custom.js`. The CPU, memory and disk tiles at the top **fill up as they get fuller**. Everything fits one screen on a PC, tablets and phones scroll. Each card shows its own app: what is playing in Jellyfin (with a pause button), the playlist Spotify Downloader is on, one block per Uptime Kuma monitor, one arc per day for internet drops. Cards you don't use leave no gap. Copy both files, they belong together. Click a card for live details: who is watching what in Jellyfin, every Uptime Kuma monitor, and the free space on each disk (click the storage number at the top). Click the **CPU** or **RAM** number for a small task manager: a 5 minute graph and every app using it, biggest first. Click the **CPU temperature** to see how warm and how busy each core is (both need `taskman.py` from [section 8](#8-install-the-automation)).

Small movements show what is going on: sound bars while Jellyfin plays (they freeze when everyone has paused), a list of streams that scrolls inside the Jellyfin card when more than two are playing, a running line while qBittorrent moves data, numbers that slide in when they change. They switch off by themselves if your device is set to reduce motion.

Delete both files if you prefer Homepage's default look. Edit `widgets.yaml` to put in your own town for the weather.

### Uptime Kuma (`:3001`)

Add an **HTTP** monitor per app (`http://host.docker.internal:8096/health` for Jellyfin, `http://sonarr:8989/ping`, `http://radarr:7878/ping`, `http://seerr:5055`, `http://qbittorrent:8080` ...). Interval 60 s, 3 retries, Discord notification. Then create a **status page** with the slug `media-server` and put all monitors on it: the dashboard card reads it from there. Expect Jellyfin to show a few minutes of "down" after each reboot while it starts.

<p align="right"><sub><a href="#contents">Back to contents</a></sub></p>

<h2 align="center" id="11-watching-from-outside-the-house"><img src="docs/ticket-11.webp" alt="11." width="138"><br>Watching from outside the house</h2>
<p align="center"><em>Your library, wherever you are.</em></p>

Use **[Tailscale](https://tailscale.com)**: a private network between your devices, no port forwarding, nothing exposed to the internet.

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
```

Install Tailscale on your phone/laptop and log in with the same account. Jellyfin is now at `http://<server-name>:8096` from anywhere. For family/friends: share the server from the Tailscale admin console (*Share…*) and they install Tailscale + the Jellyfin app.

Apps: the official **Jellyfin** apps (Android, iOS, Android TV, Fire TV, web). Web plugins (like the Moonglass theme [below](#jellyfin-plugins-worth-adding)) only show in the official apps, because those load Jellyfin's web interface. Third-party players (Findroid, Streamyfin, Infuse ...) draw their own screens.

<p align="right"><sub><a href="#contents">Back to contents</a></sub></p>

<h2 align="center" id="12-optional-extras"><img src="docs/ticket-12.webp" alt="12." width="138"><br>Optional extras</h2>
<p align="center"><em>Nice-to-haves, not need-to-haves.</em></p>

### Night sleep

Suspends the server at night and wakes it with the motherboard's own alarm clock (RTC). It warns on Discord 10 minutes before (you can change that). If someone is watching, it stays on for as long as they do, also while they are paused, and sleeps once nothing has been open in Jellyfin for 10 minutes. "Sleep soon" on the page follows the same rule. If the power comes back in the middle of the night, it goes back to sleep.

```bash
# 1. test it first: this should sleep, and come back by itself after a minute (some boards don't)
sudo rtcwake -m mem -s 60

# 2. in .env: set SLEEP_AT, WAKE_AT, JELLYFIN_API_KEY (and NET_IFACE for Wake-on-LAN),
#    then remove the # in front of COMPOSE_PROFILES and keep night-sleep in the list:
sudo ./scripts/install-night-sleep.sh
docker compose up -d
```

Open `http://SERVER-IP:8797` to stay up longer, skip tonight, or sleep in a few minutes. You can also drag the moon to the bedtime you want. **Settings** on that page changes the schedule for every night: sleep and wake time, which days, how early Discord warns you, how long to wait after the last viewer, or no night sleep at all. Saved settings replace `SLEEP_AT` and `WAKE_AT` from `.env` and work right away. **Restart** restarts only this page and the sleep scheduler, after asking you first. The server and your apps stay on.

Scroll down for the second screen, **Power history**: each day as a 24-hour strip (on, asleep, power cut), power uptime, time lost, and a log you can filter and export. There is a ready-made dashboard card at the bottom of [`homepage/services.yaml`](homepage/services.yaml). From the command line, `touch ~/.night-sleep-skip` skips one night. The page has no login, so keep it on your home network and tailnet.

![The Uptime page, tonight: the day as a sky, with the moon at bedtime](docs/night-sleep.webp)

![The Uptime page, power history: a strip for each day](docs/power-history.webp)

Everything on the server is offline while it sleeps. That is also why the daily search and health check run at 09:00 and 09:30: if your wake time is later, move them in `scripts/install.sh`.

*Updating from the older version with `night-sleep.sh`?* Run the installer again, it replaces the old timer. After any update, run `sudo systemctl restart night-sleep`, `docker compose up -d` and `docker restart sleepctl` to load the new version.

### Speedtest, Internet Outages and Spotify Downloader

Three extra pages, each with a look of its own. They are off until you name them in `.env`. Keep only the ones you want, separated by commas:

```bash
COMPOSE_PROFILES=speedtest,outages,spotify      # add night-sleep if you use it
```

```bash
mkdir -p ~/.local/state/media-server/{speedtest,outages,spotify}     # = STATE_DIR, before the first start
docker compose up -d                                                  # the first time takes a few minutes
```

Then remove the `#` signs of their cards in [`homepage/services.yaml`](homepage/services.yaml) and copy it to Homepage again ([section 10](#10-dashboard-and-monitoring)). The pages have no login, so keep them on your home network and tailnet.

**Speedtest** (`:8770`) runs Ookla's test from the server itself, so it shows your line without your Wi-Fi in the way. It can pause qBittorrent during the test and start it again afterwards. By running a test you accept [Ookla's terms](https://www.speedtest.net/about/eula) (personal use).

![The Speedtest page](docs/speedtest.webp)

**Internet Outages** (`:8099`) checks the connection every 5 seconds and measures packet loss. After a drop you get a Discord alert with how long it lasted. Each day gets a rating and a PDF report (also saved in `STATE_DIR/outages/reports`) you can send to your provider. Put your router's address in `.env` as `ROUTER_ADDRESS` and the page can tell a fault at home from a fault at the provider. Time when the server was off is not measured and counts as online.

![The Internet Outages page](docs/internet-outages.webp)

**Spotify Downloader** (`:8795`) takes a link to a playlist, album, song or artist, finds the songs on YouTube Music with [spotDL](https://github.com/spotDL/spotify-downloader) and saves them in `/data/Music` with the same folder names as Lidarr. Songs you already have are skipped, and playlists show up in Jellyfin. The shared key it comes with is often blocked, so make your own free one: create an app on [developer.spotify.com/dashboard](https://developer.spotify.com/dashboard) and fill in `SPOTIFY_CLIENT_ID` and `SPOTIFY_CLIENT_SECRET`. If downloads stop working one day, YouTube changed something. Update it with:

```bash
docker compose build --no-cache --pull spotweb && docker compose up -d
```

![The Spotify Downloader page](docs/spotify-downloader.webp)

### Live stats on your own website

[`homelab-stats/`](homelab-stats) is a small service plus a ready Next.js page that shows your server live on your website: CPU, memory, storage, uptime and a card per app. It reads the app list from Homepage's `services.yaml` and only sends out names, descriptions and numbers, never keys or addresses. It does list your container names.

1. In `.env`, set `STATS_TOKEN` (`openssl rand -hex 32`) and add `stats` to `COMPOSE_PROFILES`, then run `docker compose up -d`.
2. The service listens on `127.0.0.1:8787` only. To let your website reach it, publish that one port over HTTPS, for example with `tailscale funnel --bg 8787`. Every request for stats needs the token.
3. Copy the folders in `homelab-stats/nextjs` into your Next.js project (it uses Tailwind), and set the two values from `.env.local.example` there. The page is then at `/homelab`.

### Free Live TV

[`iptv-list.py`](scripts/iptv-list.py) fills Jellyfin's Live TV with free channels from the public [iptv-org](https://github.com/iptv-org/iptv) lists: everything from your country, plus sports, movies and kids channels in your languages. Many streams in those lists are dead, so it tests each one and keeps only those that work. It runs every morning at 08:20.

1. In `.env`, set `LIVE_TV_COUNTRY` (for example `uk`, `us`, `de`) and `LIVE_TV_LANGS` (for example `eng` or `eng,spa`). `JELLYFIN_API_KEY` must be filled in too.
2. Run `./scripts/install.sh` again to add the daily job, and `./scripts/iptv-list.py` once to make the first list (about a minute).
3. In Jellyfin: **Dashboard → Live TV → Tuner Devices → +**, type **M3U Tuner**, file `/config/iptv/channels.m3u`.

There is no programme guide, only channels. [Moonglass](#moonglass-the-theme-and-home-banner) makes Live TV open on the channel list.

### Terminal on your phone (or Claude Code)

A terminal in the browser, for looking after the server from anywhere. It keeps running when you close the tab, so you can start something on the PC and check it on your phone.

```bash
sudo apt install -y ttyd tmux && sudo systemctl disable --now ttyd    # the package starts its own copy, turn that off
./scripts/install-web-terminal.sh            # a normal shell
./scripts/install-web-terminal.sh claude     # or: open Claude Code right away
```

It prints the address and where the password is. It listens **only on your Tailscale address** (set up [section 11](#11-watching-from-outside-the-house) first). Whoever gets in can do anything your user can, so never forward this port or put it on Tailscale Funnel.

**If Claude Code asks "Trust this folder?" every time:** phones have no arrow keys, so you can't answer it there. In your *home* folder the answer is only remembered for that one session. In a normal folder it is remembered for good. The terminal therefore opens in this repo's folder: run `cd ~/media-server && claude` once from a PC, choose Yes, and the phone never sees the question.

### Jellyfin plugins worth adding

**Dashboard → Plugins → Catalog** (add the plugin's repository under *Repositories* if it isn't listed):

- **[Moonglass](https://github.com/Brian-Kareithi/Moonglass)**: the look of the original server, in one plugin. See below.
- **Intro Skipper**: "Skip Intro" button, like Netflix.
- **Open Subtitles** / **Fanart**: subtitles and better artwork.

#### Moonglass: the theme and home banner

[![The Jellyfin home page with Moonglass](https://raw.githubusercontent.com/Brian-Kareithi/Moonglass/main/docs/screenshots/home.png)](https://github.com/Brian-Kareithi/Moonglass)

A dark glass theme with a floating navbar, a Netflix-style banner with trailers on the home page, and matching login, player and admin pages. It also makes Live TV open on Channels. It needs Jellyfin 12.0 or newer, and no custom CSS or other plugins.

1. **Dashboard → Plugins → Manage Repositories**, add:

   ```
   https://raw.githubusercontent.com/Brian-Kareithi/Moonglass/main/manifest.json
   ```
2. Install **Moonglass** from the plugin list, then run `docker restart jellyfin` and refresh the browser.
3. Change the accent colour and the banner under **Dashboard → Plugins** in the side menu.

*Used Media Bar Enhanced or a custom CSS theme before?* Uninstall the first and empty the box in **Dashboard → Branding**, because Moonglass replaces both. Keep **File Transformation** if you use Intro Skipper. If the new look shows in the browser but not in the phone app, clear the app's cache (Android: App info → Storage → Clear cache).

<p align="right"><sub><a href="#contents">Back to contents</a></sub></p>

<h2 align="center" id="13-lessons-learned--troubleshooting"><img src="docs/ticket-13.webp" alt="13." width="138"><br>Lessons learned / troubleshooting</h2>
<p align="center"><em>Mistakes made so you don't have to make them too.</em></p>

Things that went wrong on the original server, so they don't go wrong on yours:

| Symptom | Cause / fix |
|---|---|
| Disk fills up twice as fast as it should | Imports are *copying*, not hardlinking. Check `category.create=mfs` in fstab (not `epmfs`), *Use Hardlinks* in Sonarr/Radarr, and that qBittorrent + Sonarr + Radarr all mount `MEDIA_POOL` as `/data`. Test: `ls -li` on a library file and its download, same inode number = hardlink. |
| After a reboot, hundreds of torrents show *missingFiles* and Sonarr re-downloads everything | A disk didn't mount (loose cable) and the apps saw an empty pool. That's exactly what `pool-ok` + the disk guard prevent. Fix the cable, reboot, and `pool-recover.sh` cleans up. Check disks with `sudo smartctl -a /dev/sdX` (watch *Reallocated_Sector_Ct*, *Current_Pending_Sector*). |
| Jellyfin takes 10-15 min to come up after a power cut | Cold disk cache plus every container starting at once. That's why `staggered-start` exists. An SSD for the OS + `APPDATA` fixes it for good. |
| Buffering on remote streams | Remote viewers counted as "local" (no bitrate cap), or a high-bitrate remux transcoding on the CPU. Set Jellyfin's LAN networks correctly, a remote bitrate limit, and prefer x264. |
| Server load goes through the roof after a big re-search | FlareSolverr opens a headless Chrome per Cloudflare request. `docker restart flaresolverr` and it calms down. Avoid giving the `flaresolverr` tag to indexers that don't need it. |
| qBittorrent answers 409 when Sonarr sends a torrent | The same torrent (same hash) is already in qBittorrent, maybe under another category. Remove the old one. |
| Sonarr: "manual interaction required" | `arr-interaction-alert.py` fixes most of these. For the rest, its Discord message says why. Also check the torrent's files in qBittorrent: files set to *Do not download* make a pack "incomplete". |
| Seerr or Homepage can't reach Jellyfin, but your browser can | A firewall. Jellyfin is on the host network, so `ufw` blocks the other containers. See the rules in [section 3](#3-install-the-os-and-docker). |
| Nothing happens at the time a job should run | The server was asleep or off. Cron does not catch up on missed jobs. `./scripts/daily-health.py --dry-run` names every job that is late or never ran. |
| A nightly backup or script failed for weeks and nobody noticed | It happened here. That's why `daily-health.py` reports every day, including when all is well. |
| Release had `.exe` / `.lnk` files, or is a `.zip` | Fake, usually malware. Often a new episode with a huge seeder count, sometimes with a small "readme" video beside the program. The scripts remove and blocklist these. Never run anything from a download. |
| Removed a fake and Sonarr grabbed another one | Marking a download as failed starts a new search straight away. Remove it from **Activity → Queue** with *Blocklist* and without searching again, then pick a release yourself with *Interactive Search*. |
| Disks fill up although the library is small | Seeding torrents whose library file was replaced or deleted still use space. Compare `du -sh /mnt/media/*`, and remove old torrents **with their files** in qBittorrent. |
| Phone notification shows a big icon, or only a file name like `warn.png` | The icons were attached to the message. `discord_card.py` now links them, and sends a line of plain text for the notification. Run `git pull` if yours is older. |
| Prowlarr: "Indexers have no definition and will not work" | Prowlarr dropped support for that site (it happened to EZTV in December 2026). It can't be added back: delete the indexer and use the others. |
| A Jellyfin plugin is installed but nothing changed | Plugins only start after Jellyfin restarts: `docker restart jellyfin`, then refresh the browser with Ctrl+F5. |
| CPU, RAM or temperature popup says "Couldn't load live data" | The browser can't reach port 8796. Check `systemctl --user status taskman`, and your firewall ([section 3](#3-install-the-os-and-docker)). The dashboard must be opened on port 3000 over plain `http`. |
| Temperature popup shows no cores | Run `systemctl --user restart taskman` after updating. If it stays empty, your processor has one sensor for all its cores, which is normal on most AMD chips. |
| CPU is always around one full core busy | Look at the CPU popup. qBittorrent does this when it keeps a very large number of torrents active at once: remove or pause old ones you no longer want to seed. |
| An optional page keeps restarting with "Permission denied" | Docker made its folder before you did, so it belongs to root. `sudo chown -R $USER:$USER ~/.local/state/media-server`, then `docker compose up -d`. |
| Discord webhook returns 403 from a script | Discord blocks Python's default User-Agent. The scripts send their own (see `common.py`). |
| Pasted a magnet and it's stuck at 0% | Its trackers are often dead. In qBittorrent: right-click → *Edit trackers*, add a few live public trackers (search "newTrackon"). |

<p align="right"><sub><a href="#contents">Back to contents</a></sub></p>

<h2 align="center" id="14-day-to-day"><img src="docs/ticket-14.webp" alt="14." width="138"><br>Day-to-day</h2>
<p align="center"><em>What's left to do once it's running. Not much.</em></p>

```bash
# update everything (monthly is fine)
cd ~/media-server && docker compose pull && docker compose up -d && docker image prune -f

# what's running / logs of one app
docker compose ps
docker logs -f --tail 100 sonarr

# back up the app configs (databases, settings), the important part, while the apps are stopped
docker compose stop && sudo tar czf ~/appdata-$(date +%F).tar.gz -C "$(grep ^APPDATA= .env | cut -d= -f2)" . && docker compose start
```

> [!IMPORTANT]
> The media itself is replaceable (it can be re-downloaded). `APPDATA` is your watch history, users, requests and settings: back that up somewhere else (another disk, cloud).

### Repo layout

<details>
<summary>Show every folder</summary>

```
.
├── docker-compose.yml        the whole stack
├── .env.example              every setting in one place (copy to .env)
├── scripts/
│   ├── install.sh            installs cron jobs + services
│   ├── common.py             shared helpers (reads .env, API keys)
│   ├── discord_card.py       sends the Discord cards (icons in icons/)
│   ├── pool-ok               "are all media disks mounted?"
│   ├── staggered-start.sh    boot order + watchdog + disk guard (service)
│   ├── pool-recover.sh       clean-up after a disk came back
│   ├── daily-health.py       the morning report
│   ├── powerwatch.py         power-cut alert (container)
│   ├── taskman.py            per-app CPU and RAM, and core temperatures, for the dashboard (service)
│   ├── fake_check.py         spots programs posing as videos
│   ├── stuck-torrent-replacer.py
│   ├── arr-interaction-alert.py
│   ├── unreleased-guard.py
│   ├── media-sort.py
│   ├── seerr-cancel-available.py
│   ├── arr-missing-search.sh
│   ├── night-sleepd.py       optional: night sleep
│   ├── install-night-sleep.sh
│   ├── iptv-list.py          optional: free Live TV channels
│   └── install-web-terminal.sh   optional: terminal in the browser
├── sleepctl/                 optional: the night sleep + uptime page
├── speedtest/                optional: the Speedtest page
├── outages/                  optional: the Internet Outages page, alerts and PDF reports
├── spotify/                  optional: the Spotify Downloader page
├── homelab-stats/            optional: live server stats for your own website
└── homepage/                 dashboard config, theme and popups
```

</details>

<p align="right"><sub><a href="#contents">Back to contents</a></sub></p>

<p align="center"><img src="docs/end.webp" alt="Enjoy the film" width="100%"></p>

<div align="center">

If something in this guide doesn't work for you, feel free to open an issue.

**[Brian Kareithi](https://github.com/Brian-Kareithi)** · Licensed under [MIT](LICENSE)

</div>
