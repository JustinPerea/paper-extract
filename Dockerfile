FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    pandoc \
    poppler-utils \
    tesseract-ocr \
    tesseract-ocr-eng \
    texlive-latex-base \
    texlive-latex-recommended \
    texlive-latex-extra \
    texlive-fonts-recommended \
    texlive-xetex \
    texlive-luatex \
    texlive-bibtex-extra \
    biber \
    ca-certificates \
    git \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --shell /bin/bash paperextract

WORKDIR /app
COPY pyproject.toml ./
COPY harness ./harness

RUN pip install --no-cache-dir .

USER paperextract
ENTRYPOINT ["paper-extract"]
CMD ["doctor"]
