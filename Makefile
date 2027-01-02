NAME		:= switchtop
VERSION		?= 1.1.0
RELEASE		?= 1
DESCRIPTION	:= top-like per-port bandwidth monitor for SNMP-enabled switches
MAINTAINER	?= $(shell git config user.name 2>/dev/null || echo "Unknown") <$(shell git config user.email 2>/dev/null || echo "unknown@localhost")>
LICENSE		?= GPL-2.0-or-later

ifeq ($(shell uname -s),Darwin)
PREFIX		?= /usr/local
else
PREFIX		?= /usr
endif
DESTDIR		?=
BINDIR		:= $(PREFIX)/bin
MANDIR		:= $(PREFIX)/share/man
WEBDIR		:= $(PREFIX)/share/$(NAME)/web

BUILDDIR	:= build
DISTDIR		:= dist

MANPAGES	:= man/$(NAME).1 man/$(NAME).conf.5
WEBFILES	:= web/index.html web/$(NAME).css web/$(NAME).js

# Arch package
ARCH_DIR	:= $(BUILDDIR)/arch
ARCH_FILE	:= $(DISTDIR)/$(NAME)-$(VERSION)-$(RELEASE)-any.pkg.tar.zst
ARCH_DEPENDS	:= 'python' 'net-snmp' 'iputils'
ARCH_OPTDEPENDS	:= 'avahi: mDNS discovery of switches'

# Debian/Ubuntu package
DEB_ARCH	:= all
DEB_DEPENDS	:= python3, snmp, iputils-ping
DEB_RECOMMENDS	:= avahi-utils
DEB_DIR		:= $(BUILDDIR)/deb
DEB_ROOT	:= $(DEB_DIR)/root
DEB_FILE	:= $(DISTDIR)/$(NAME)_$(VERSION)-$(RELEASE)_$(DEB_ARCH).deb

# Source tarball of GIT_REF, also used by the Homebrew formula
TARBALL		:= $(DISTDIR)/$(NAME)-$(VERSION).tar.gz
GIT_REF		?= HEAD

# Homebrew formula, to publish in a tap (e.g. a homebrew-tap repository)
HOMEPAGE	?= https://github.com/oso/$(NAME)
BREW_URL	?= $(HOMEPAGE)/releases/download/v$(VERSION)/$(notdir $(TARBALL))
BREW_DESC	:= Top-like per-port bandwidth monitor for SNMP-enabled switches
BREW_PYTHON	?= python@3.14
BREW_FORMULA	:= $(DISTDIR)/$(NAME).rb

# GitHub release v$(VERSION) of HEAD, with the packages as assets
REMOTE		?= origin
TAG		:= v$(VERSION)
RELEASE_FILES	:= $(TARBALL) $(ARCH_FILE) $(DEB_FILE) $(BREW_FORMULA)

PYTHON		?= python3
PYTEST_ARGS	?= -v

# Simulated network to run switchtop on, and options of switchtop
NETWORK		?= office
ARGS		?=

# Screencast of the interactive screen, captured from a detached tmux session
SCREENCAST	?= docs/screencast.gif
SCREENCAST_CMD	?= $(PYTHON) -B tests/demo.py $(NETWORK)
SCREENCAST_ARGS	?= -V traffic
SCREENCAST_COLS	?= 118
SCREENCAST_ROWS	?= 36
SCREENCAST_WAIT	?= 5
SCREENCAST_VIEWS ?= 6
SCREENCAST_FONT	 = $(shell fc-match -f '%{file}' 'DejaVu Sans Mono')
SCREENCAST_BOLD	 = $(shell fc-match -f '%{file}' 'DejaVu Sans Mono:bold')
SCREENCAST_DIR	:= $(BUILDDIR)/screencast
TMUX_CAST	:= tmux -L $(NAME)-screencast -f /dev/null

TAR_OPTS	:= --owner=0 --group=0 --numeric-owner --sort=name \
		   --mtime=@$(shell stat -c %Y $(NAME) 2>/dev/null \
				|| stat -f %m $(NAME)) \
		   --format=gnu

.PHONY: all install uninstall arch deb packages tarball brew release \
	screencast test check demo clean

all: packages

# No install -D, which BSD and macOS do not have
install:
	install -d $(DESTDIR)$(BINDIR) $(DESTDIR)$(MANDIR)/man1 \
		$(DESTDIR)$(MANDIR)/man5 $(DESTDIR)$(WEBDIR)
	install -m755 $(NAME) $(DESTDIR)$(BINDIR)/$(NAME)
	install -m644 man/$(NAME).1 $(DESTDIR)$(MANDIR)/man1/$(NAME).1
	install -m644 man/$(NAME).conf.5 \
		$(DESTDIR)$(MANDIR)/man5/$(NAME).conf.5
	install -m644 $(WEBFILES) $(DESTDIR)$(WEBDIR)

uninstall:
	rm -f $(DESTDIR)$(BINDIR)/$(NAME)
	rm -f $(DESTDIR)$(MANDIR)/man1/$(NAME).1
	rm -f $(DESTDIR)$(MANDIR)/man5/$(NAME).conf.5
	rm -f $(addprefix $(DESTDIR)$(WEBDIR)/,$(notdir $(WEBFILES)))
	-rmdir $(DESTDIR)$(WEBDIR) $(DESTDIR)$(PREFIX)/share/$(NAME)

packages: arch deb

# Needs pytest and the net-snmp tools
test check:
	$(PYTHON) -B -m pytest $(PYTEST_ARGS) tests

# Needs the net-snmp tools
demo:
	$(PYTHON) -B tests/demo.py $(NETWORK) $(ARGS)

# ---------------------------------------------------------------------------
# Arch Linux (.pkg.tar.zst) via makepkg
# ---------------------------------------------------------------------------
arch: $(NAME) $(MANPAGES) $(WEBFILES)
	rm -rf $(ARCH_DIR)
	mkdir -p $(ARCH_DIR) $(DISTDIR)
	cp $(NAME) $(MANPAGES) $(WEBFILES) $(ARCH_DIR)/
	{ \
	echo "# Maintainer: $(MAINTAINER)"; \
	echo "pkgname=$(NAME)"; \
	echo "pkgver=$(VERSION)"; \
	echo "pkgrel=$(RELEASE)"; \
	echo "pkgdesc='$(DESCRIPTION)'"; \
	echo "arch=('any')"; \
	echo "license=('$(LICENSE)')"; \
	echo "depends=($(ARCH_DEPENDS))"; \
	echo "optdepends=($(ARCH_OPTDEPENDS))"; \
	echo "source=('$(NAME)' '$(NAME).1' '$(NAME).conf.5' $(foreach f,$(notdir $(WEBFILES)),'$(f)'))"; \
	echo "sha256sums=('SKIP' 'SKIP' 'SKIP' $(foreach f,$(WEBFILES),'SKIP'))"; \
	echo ""; \
	echo "package() {"; \
	echo "	install -Dm755 \"\$$srcdir/$(NAME)\" \"\$$pkgdir/usr/bin/$(NAME)\""; \
	echo "	install -Dm644 \"\$$srcdir/$(NAME).1\" \"\$$pkgdir/usr/share/man/man1/$(NAME).1\""; \
	echo "	install -Dm644 \"\$$srcdir/$(NAME).conf.5\" \"\$$pkgdir/usr/share/man/man5/$(NAME).conf.5\""; \
	echo "	install -Dm644 -t \"\$$pkgdir/usr/share/$(NAME)/web\" $(notdir $(WEBFILES))"; \
	echo "}"; \
	} > $(ARCH_DIR)/PKGBUILD
	cd $(ARCH_DIR) && PKGDEST=$(CURDIR)/$(DISTDIR) makepkg -f --nodeps

# ---------------------------------------------------------------------------
# Debian/Ubuntu (.deb), built with ar + tar (no dpkg-deb/fakeroot needed)
# ---------------------------------------------------------------------------
deb: $(DEB_FILE)

$(DEB_FILE): $(NAME) $(MANPAGES) $(WEBFILES) Makefile
	rm -rf $(DEB_DIR)
	mkdir -p $(DEB_ROOT)/DEBIAN $(DISTDIR)
	$(MAKE) --no-print-directory install DESTDIR=$(CURDIR)/$(DEB_ROOT) PREFIX=/usr
	gzip -9n $(DEB_ROOT)/usr/share/man/man1/$(NAME).1 \
		$(DEB_ROOT)/usr/share/man/man5/$(NAME).conf.5
	{ \
	echo "Package: $(NAME)"; \
	echo "Version: $(VERSION)-$(RELEASE)"; \
	echo "Architecture: $(DEB_ARCH)"; \
	echo "Maintainer: $(MAINTAINER)"; \
	echo "Installed-Size: $$(du -sk $(DEB_ROOT)/usr | cut -f1)"; \
	echo "Depends: $(DEB_DEPENDS)"; \
	echo "Recommends: $(DEB_RECOMMENDS)"; \
	echo "Section: net"; \
	echo "Priority: optional"; \
	echo "Description: $(DESCRIPTION)"; \
	} > $(DEB_ROOT)/DEBIAN/control
	mkdir -p $(DEB_ROOT)/usr/share/doc/$(NAME)
	{ \
	echo "Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/"; \
	echo "Upstream-Name: $(NAME)"; \
	echo ""; \
	echo "Files: *"; \
	echo "Copyright: $(MAINTAINER)"; \
	echo "License: $(LICENSE)"; \
	echo " This program is free software; you can redistribute it and/or modify"; \
	echo " it under the terms of the GNU General Public License as published by"; \
	echo " the Free Software Foundation; either version 2 of the License, or"; \
	echo " (at your option) any later version."; \
	echo " ."; \
	echo " On Debian systems, the full text of the GNU General Public License"; \
	echo " version 2 can be found in /usr/share/common-licenses/GPL-2."; \
	} > $(DEB_ROOT)/usr/share/doc/$(NAME)/copyright
	chmod 644 $(DEB_ROOT)/usr/share/doc/$(NAME)/copyright
	cd $(DEB_ROOT) && find usr -type f -exec md5sum {} + > DEBIAN/md5sums
	echo "2.0" > $(DEB_DIR)/debian-binary
	tar $(TAR_OPTS) -C $(DEB_ROOT)/DEBIAN -czf $(DEB_DIR)/control.tar.gz ./control ./md5sums
	tar $(TAR_OPTS) -C $(DEB_ROOT) -czf $(DEB_DIR)/data.tar.gz ./usr
	rm -f $@
	ar rc $@ $(DEB_DIR)/debian-binary $(DEB_DIR)/control.tar.gz $(DEB_DIR)/data.tar.gz

# ---------------------------------------------------------------------------
# Source tarball of GIT_REF (default: HEAD), e.g. for a GitHub release
# ---------------------------------------------------------------------------
tarball:
	mkdir -p $(DISTDIR)
	git archive --format=tar --prefix=$(NAME)-$(VERSION)/ $(GIT_REF) \
		| gzip -9n > $(TARBALL)

# ---------------------------------------------------------------------------
# Homebrew formula of the tarball, downloaded from BREW_URL (default: the
# asset of the GitHub release v$(VERSION)), e.g.:
#   make brew VERSION=1.0.0 GIT_REF=v1.0.0
# ---------------------------------------------------------------------------
brew: tarball homebrew/$(NAME).rb.in
	sha256=`sha256sum $(TARBALL) 2>/dev/null \
		|| shasum -a 256 $(TARBALL)`; \
	sed -e 's|@DESCRIPTION@|$(BREW_DESC)|' \
		-e 's|@HOMEPAGE@|$(HOMEPAGE)|' \
		-e 's|@URL@|$(BREW_URL)|' \
		-e "s|@SHA256@|$${sha256%% *}|" \
		-e 's|@LICENSE@|$(LICENSE)|' \
		-e 's|@PYTHON@|$(BREW_PYTHON)|' \
		homebrew/$(NAME).rb.in > $(BREW_FORMULA)

# ---------------------------------------------------------------------------
# GitHub release (needs gh): tag HEAD as v$(VERSION), build the packages,
# push the tag and create the release with the packages attached, e.g.:
#   make release VERSION=1.0.0
# The packages are built before tagging, so a failed build leaves no tag.
# ---------------------------------------------------------------------------
release:
	@test -z "$$(git status --porcelain)" \
		|| { echo "release: working tree is not clean" >&2; exit 1; }
	@! git rev-parse -q --verify refs/tags/$(TAG) >/dev/null \
		|| { echo "release: tag $(TAG) already exists" >&2; exit 1; }
	@command -v gh >/dev/null \
		|| { echo "release: gh is not installed" >&2; exit 1; }
	rm -f $(RELEASE_FILES)
	$(MAKE) --no-print-directory arch deb brew GIT_REF=HEAD
	git tag -a $(TAG) -m "$(NAME) $(VERSION)"
	git push $(REMOTE) $(TAG)
	gh release create $(TAG) --verify-tag --title "$(NAME) $(VERSION)" \
		--generate-notes $(RELEASE_FILES)

# ---------------------------------------------------------------------------
# README screencast of the demo, showing SCREENCAST_VIEWS views in turn (needs
# tmux, python-pillow, a monospace font and the net-snmp tools). The rates of
# a view are only known after two polls, hence the wait before its frames.
# To capture real switches instead, e.g.:
#   make screencast SCREENCAST_CMD=./switchtop SCREENCAST_ARGS="-i 1 192.168.1.2"
# ---------------------------------------------------------------------------
screencast: $(NAME) tools/ansi2gif.py
	rm -rf $(SCREENCAST_DIR)
	mkdir -p $(SCREENCAST_DIR) $(dir $(SCREENCAST))
	$(TMUX_CAST) kill-server 2>/dev/null || true
	$(TMUX_CAST) new-session -d -x $(SCREENCAST_COLS) -y $(SCREENCAST_ROWS) \
		-e TERM=xterm-256color '$(SCREENCAST_CMD) $(SCREENCAST_ARGS)'
	sleep $(SCREENCAST_WAIT)
	trap '$(TMUX_CAST) kill-server' EXIT; \
	for view in $$(seq $(SCREENCAST_VIEWS)); do \
		sleep 2; \
		for frame in 1 2 3 4; do \
			sleep 1; \
			$(TMUX_CAST) capture-pane -e -p \
				> $(SCREENCAST_DIR)/$$view-$$frame.ansi || exit 1; \
		done; \
		$(TMUX_CAST) send-keys v; \
	done
	$(PYTHON) tools/ansi2gif.py --cols $(SCREENCAST_COLS) \
		--rows $(SCREENCAST_ROWS) --frame-ms 1000 --title $(NAME) \
		--font '$(SCREENCAST_FONT)' --bold-font '$(SCREENCAST_BOLD)' \
		$(SCREENCAST_DIR)/*.ansi $(SCREENCAST)

clean:
	rm -rf $(BUILDDIR) $(DISTDIR)
