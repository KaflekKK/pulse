# <img src="assets/pulse-256.png" width="40" align="center"> Pulse

Własny Spotify bez reklam: muzyka z YouTube i z Twoich plików, playlisty, teksty piosenek i status na Discordzie.

## Co potrafi
- **＋ Dodaj utwór**: wklejasz link z YouTube (utwór albo całą playlistę) i audio się pobiera
- **Własne pliki**: mp3, ogg, opus, flac, m4a, wav (przycisk albo przeciągnij na okno)
- **Playlisty**: tworzenie, zmiana nazwy, przeciąganie kolejności
- **Tekst piosenki 🎤**: synchronizowany jak karaoke, klik w linijkę przewija utwór
- **Discord Rich Presence**: „Słucha **Pulse**”, w profilu tytuł, wykonawca, okładka i pasek z minutą
- Losowo, powtarzanie, kolejka, wyszukiwarka, sterowanie z klawiszy multimedialnych

## Instalacja

### Arch Linux / Debian / Ubuntu
```bash
./install.sh
```
Sam wykryje system, zbuduje paczkę (`pacman` albo `.deb`) i zainstaluje ją razem z zależnościami z oficjalnych repozytoriów. Potem Pulse będzie w menu aplikacji.

Ręcznie:
- **Arch:** `cd packaging/arch && makepkg -si`
- **Debian:** `bash packaging/debian/build-deb.sh && sudo apt install ./dist/pulse-music_*_all.deb`

Na Archu warto też zainstalować `sudo pacman -S deno`, bo yt-dlp korzysta z niego przy YouTube.

### Windows
Uruchom instalator `PulseSetup-1.0.0.exe`. Instaluje się jak Spotify: bez admina, ze skrótem w menu Start i na pulpicie.

Instalator zbudujesz na dwa sposoby:
1. **Na Windowsie:** kliknij dwa razy `build_windows.bat`. Gotowy plik pojawi się w `dist\`.
2. **Na GitHubie:** wrzuć repo, wejdź w *Actions → Build Pulse → Run workflow*. Dostaniesz `.exe`, `.deb` i paczkę Archa naraz.

## Discord
Ustawienia ⚙️ → wklej **Application ID**:
1. Wejdź na https://discord.com/developers/applications → **New Application** i nazwij ją **Pulse**
2. Skopiuj *Application ID*
3. *Rich Presence → Art Assets*: wgraj `assets/pulse-512.png` pod nazwą **logo**

Działa ze zwykłym Discordem, wersjami flatpak i snap oraz z Vesktopem.

## Dane
Muzyka, baza i ustawienia:
- Linux: `~/.local/share/pulse/`
- Windows: `%APPDATA%\Pulse\`

Odinstalowanie nie usuwa Twojej muzyki.

## Tryb serwera (Proxmox / kontener, słuchanie z telefonu)
```bash
pulse-music --server          # albo: python3 app.py
```
Działa na porcie 8080. Wystawiając do internetu, daj przed nim reverse proxy z hasłem, bo Pulse nie ma logowania.

## Uruchomienie ze źródeł (bez instalacji)
```bash
python3 pulse.py              # okno
python3 pulse.py --browser    # w przeglądarce
```
