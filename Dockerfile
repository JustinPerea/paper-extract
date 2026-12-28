# The tool versions the saved results were made with, as far as Debian has them. harness/tests/results/linux_2026-12-24.md lists
# what still differs. Debian 13 has TeX Live 2024, like the saved results; its packages still get small updates.
FROM python:3.12-slim-trixie@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# texlive-plain-generic: soul, listofitems; -publishers: revtex; -science: mhchem; -fonts-extra: XCharter, STIX Two Math.
# ghostscript converts EPS figures.
RUN apt-get update && apt-get install -y --no-install-recommends \
    poppler-utils \
    ghostscript \
    texlive-latex-base \
    texlive-latex-recommended \
    texlive-latex-extra \
    texlive-fonts-recommended \
    texlive-fonts-extra \
    texlive-plain-generic \
    texlive-publishers \
    texlive-science \
    texlive-xetex \
    texlive-luatex \
    texlive-bibtex-extra \
    biber \
    ca-certificates \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/*

# Debian's pandoc is too old: it leaves raw LaTeX in five of the test papers. This is the version of the saved results.
RUN set -e; \
    case "$(dpkg --print-architecture)" in \
      amd64) sum=8f8f67fdd540b6519326b0ac49d5c55c5d5d15e43920e80a086e02c8aff83268 ;; \
      arm64) sum=4ef2997ff0fa7f86ada5a217722f4f732293e38518b4442ececce16628bd0e44 ;; \
      *) echo "no pandoc build for this processor" >&2; exit 1 ;; \
    esac; \
    v=3.7.0.2; f="pandoc-$v-linux-$(dpkg --print-architecture).tar.gz"; \
    curl -fsSL -o /tmp/pandoc.tar.gz "https://github.com/jgm/pandoc/releases/download/$v/$f"; \
    echo "$sum  /tmp/pandoc.tar.gz" | sha256sum -c -; \
    tar -xzf /tmp/pandoc.tar.gz -C /usr/local --strip-components=1 --no-same-owner; \
    rm /tmp/pandoc.tar.gz

# Tesseract 5.5.1, from conda-forge. Debian's 5.5.0 reads fewer axis numbers: three charts of 2611.34234 lose their scale.
RUN set -e; \
    case "$(dpkg --print-architecture)" in \
      amd64) a=64; sum=9496f94a8b78c536573c93d946ec9bba74bd9ff79ee55aaa4b546e30db8f511b ;; \
      arm64) a=aarch64; sum=0289350c2c89f7410554041e25b444cce30df326b227e70ead3e4a1e0b316286 ;; \
    esac; \
    curl -fsSL -o /tmp/micromamba "https://github.com/mamba-org/micromamba-releases/releases/download/2.3.3-0/micromamba-linux-$a"; \
    echo "$sum  /tmp/micromamba" | sha256sum -c -; \
    chmod +x /tmp/micromamba; \
    /tmp/micromamba create -y -q -r /tmp/mamba -p /opt/tesseract --override-channels -c conda-forge tesseract=5.5.1 leptonica=1.86.0; \
    ln -s /opt/tesseract/bin/tesseract /usr/local/bin/tesseract; \
    rm -rf /tmp/micromamba /tmp/mamba; \
    tesseract --version

# The STIX Two fonts, which name the unlabelled symbols of some PDFs (1602.03837)
RUN set -e; \
    d=/usr/local/share/fonts/stix-two; mkdir -p "$d"; \
    curl -fsSL -o "$d/STIXTwoText-Italic.ttf" \
      "https://raw.githubusercontent.com/stipub/stixfonts/v2.13b171/fonts/variable_ttf/STIXTwoText-Italic%5Bwght%5D.ttf"; \
    echo "88c0e2e316eaff56eddc9e51e4850317e2a1e490bbf758b2dec4793aedba9c74  $d/STIXTwoText-Italic.ttf" | sha256sum -c -; \
    ln -s /usr/share/texlive/texmf-dist/fonts/opentype/public/stix2-otf/STIXTwoMath-Regular.otf "$d/"

# The outlines of TeX's T1 and TS1 fonts. Without them our build has only bitmaps, borrows the shapes of cmr10, and prints an accent for _ and "ro" for
# a circled r. Its pages then look unlike the published ones: 35 more labels lose their page, and 2611.34722 fails.
RUN apt-get update && apt-get install -y --no-install-recommends cm-super && rm -rf /var/lib/apt/lists/* && kpsewhich sftt1000.pfb sfrm1000.pfb

RUN useradd --create-home --shell /bin/bash paperextract

WORKDIR /app
COPY pyproject.toml constraints.txt README.md LICENSE ./
COPY harness ./harness

RUN pip install --no-cache-dir . -c constraints.txt

USER paperextract
ENTRYPOINT ["paper-extract"]
CMD ["doctor"]
