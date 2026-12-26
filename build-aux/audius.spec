%global app_id io.github.djshiye.Audius
# One package for every Fedora: the code lives in %{_datadir}/%{name} (not in a
# python3.X site-packages) and runs on the system's /usr/bin/python3, so nothing
# may pin a Python version. Nothing should generate one; this is the safety net.
%global __requires_exclude ^python\\(abi\\)
%global __brp_python_bytecompile %{nil}

Name:           audius
Version:        1.2.0
# CI appends .<commit count> so every build from main is a newer release.
Release:        1%{?release_suffix}%{?dist}
Summary:        Gain, monitoring and routing for the RME Babyface Pro FS

License:        MIT
URL:            https://github.com/djshiye/audius
Source0:        %{name}-%{version}.tar.gz
# The public package signing key; CI exports it from the signing secret.
Source1:        RPM-GPG-KEY-djshiye
BuildArch:      noarch

BuildRequires:  python3
BuildRequires:  desktop-file-utils
BuildRequires:  appstream
BuildRequires:  alsa-lib

Requires:       python3-gobject
# GTK's Python bindings need its cairo-1.0 typelib; Fedora 44 stopped pulling it in on its own.
Requires:       gobject-introspection
Requires:       gtk4
Requires:       libadwaita >= 1.6
Requires:       webkitgtk6.0
Requires:       alsa-lib
Requires:       gstreamer1-plugins-good
Requires:       pipewire-gstreamer
Requires:       pipewire-utils
Requires:       hicolor-icon-theme

%description
A control panel for the RME Babyface Pro FS in Class Compliant mode, where
RME's TotalMix FX isn't available: mic gain with live levels, 48V and PAD,
switching between headphones and speakers, a per-output mixer, a routing grid,
scenes and undo. It drives the Linux kernel's Babyface Pro mixer controls and
works around a bug in them (see docs/KERNEL-BUG.md).

%prep
%autosetup -n %{name}-%{version}

%build

%install
# The whole package tree, including the web interface under audius/ui.
install -d %{buildroot}%{_datadir}/%{name}
cp -r audius %{buildroot}%{_datadir}/%{name}/
find %{buildroot}%{_datadir}/%{name} -name __pycache__ -prune -exec rm -rf {} +
find %{buildroot}%{_datadir}/%{name} -type d -exec chmod 0755 {} +
find %{buildroot}%{_datadir}/%{name} -type f -exec chmod 0644 {} +
install -d %{buildroot}%{_bindir}
printf '#!/usr/bin/python3 -sP\nimport sys\nsys.path.insert(0, "%{_datadir}/%{name}")\nfrom audius.app import main\nsys.exit(main())\n' > %{buildroot}%{_bindir}/audius
chmod 0755 %{buildroot}%{_bindir}/audius
install -Dpm 0644 data/%{app_id}.desktop %{buildroot}%{_datadir}/applications/%{app_id}.desktop
# Lets the session bus start Audius without a window for SoundMix (docs/LISTEN1.md).
install -Dpm 0644 data/%{app_id}.service %{buildroot}%{_datadir}/dbus-1/services/%{app_id}.service
install -Dpm 0644 data/%{app_id}.metainfo.xml %{buildroot}%{_metainfodir}/%{app_id}.metainfo.xml
install -Dpm 0644 data/icons/%{app_id}.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/%{app_id}.svg
install -Dpm 0644 data/icons/%{app_id}-symbolic.svg %{buildroot}%{_datadir}/icons/hicolor/symbolic/apps/%{app_id}-symbolic.svg
# Keeps the boot-time sound restore from overriding the Babyface volume knob: right after the
# shutdown save, the saved Main-Out volumes go back to the driver's "never written" placeholder.
# alsa-state is Fedora's default; alsa-store saves instead on systems without the daemon. Never
# at boot: the card is restored twice there (udev, then alsa-state), see tools/keep-knob-volumes.py.
install -Dpm 0755 tools/keep-knob-volumes.py %{buildroot}%{_libexecdir}/%{name}/keep-knob-volumes
for unit in alsa-state alsa-store; do
  install -Dpm 0644 data/systemd/$unit.conf %{buildroot}%{_prefix}/lib/systemd/system/$unit.service.d/audius-keep-knob.conf
done
# The DNF repository definition and its signing key, so the repository keeps itself configured.
install -Dpm 0644 build-aux/%{name}.repo %{buildroot}%{_sysconfdir}/yum.repos.d/%{name}.repo
install -Dpm 0644 %{SOURCE1} %{buildroot}%{_sysconfdir}/pki/rpm-gpg/RPM-GPG-KEY-djshiye-%{name}

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/%{app_id}.desktop
appstreamcli validate --no-net --explain %{buildroot}%{_metainfodir}/%{app_id}.metainfo.xml
/usr/bin/python3 -m unittest discover -s tests

%files
%license LICENSE
%doc README.md docs/KERNEL-BUG.md docs/LISTEN1.md
%{_bindir}/audius
%{_datadir}/%{name}/
%{_datadir}/applications/%{app_id}.desktop
%{_datadir}/dbus-1/services/%{app_id}.service
%{_metainfodir}/%{app_id}.metainfo.xml
%{_datadir}/icons/hicolor/scalable/apps/%{app_id}.svg
%{_datadir}/icons/hicolor/symbolic/apps/%{app_id}-symbolic.svg
%{_libexecdir}/%{name}/
%dir %{_prefix}/lib/systemd/system/alsa-state.service.d
%dir %{_prefix}/lib/systemd/system/alsa-store.service.d
%{_prefix}/lib/systemd/system/alsa-state.service.d/audius-keep-knob.conf
%{_prefix}/lib/systemd/system/alsa-store.service.d/audius-keep-knob.conf
# Plain %%config, not noreplace: if the repository ever moves, an upgrade moves
# users with it (a hand-edited copy is kept as .rpmsave).
%config %{_sysconfdir}/yum.repos.d/%{name}.repo
%{_sysconfdir}/pki/rpm-gpg/RPM-GPG-KEY-djshiye-%{name}

%changelog
* Sat Dec 26 2026 Dino Klisura <115914552+djshiye@users.noreply.github.com> - 1.2.0-1
- SoundMix can show the listening presets and the headphone and speaker volumes, with the same
  protections as the Audius window; Audius answers it without opening a window
- Volumes set in the Audius window stop counting as fresh once it has been in the background
  for 5 seconds, not only when you come back to it

* Sat Dec 26 2026 Dino Klisura <115914552+djshiye@users.noreply.github.com> - 1.1.2-1
- Full audit: Dim stays on when you switch between headphones and speakers, Undo is available
  right after every action, and double-clicking a routing square no longer connects it first
- Quitting lets a running fade finish instead of leaving the output partway
- The one-time notice about a saved headphone volume is really shown
- The window no longer freezes while the level meters look for the Babyface in PipeWire
  (when it comes back from another workspace, or for up to 3 s if PipeWire is stuck)

* Wed Nov 25 2026 Dino Klisura <115914552+djshiye@users.noreply.github.com> - 1.1.1-1
- The headphone volume no longer drops when you scroll it after using the Babyface knob
- The boot-time sound restore no longer pulls the headphones back to an old level: alsa-state
  and alsa-store drop-ins reset the saved Babyface output volumes right after the shutdown save
- Volumes set in an earlier boot count as unknown; unknown volumes can't be nudged by scrolling
- Remove any hand-made drop-in that resets the saved volumes at boot: Fedora restores twice at
  boot, so a reset between the two restores would silence the headphones

* Wed Nov 04 2026 Dino Klisura <115914552+djshiye@users.noreply.github.com> - 1.1.0-1
- One package for every Fedora release: installed under /usr/share/audius, runs on any Python 3
- Signed DNF repository on GitHub Pages; the package installs its own repository file and key

* Wed Oct 07 2026 Dino Klisura <115914552+djshiye@users.noreply.github.com> - 1.0.0-1
- First release
