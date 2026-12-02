"""Reúne avisos de las dependencias del contador, sin leer datos del usuario.

Los wheels no siempre traen todos los textos (Vosk 0.3.45, por ejemplo).
Los textos faltantes de componentes nativos se obtienen de sus fuentes oficiales
por HTTPS durante la compilación; la aplicación distribuida no usa esta red.
"""
import argparse
from importlib import metadata
import json
from pathlib import Path
import re
import shutil
import sys
import urllib.request

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


ROOT = Path(__file__).resolve().parent.parent
LICENSE_WORDS = ("license", "licence", "copying", "notice", "copyright")
OFFICIAL_TEXTS = {
    "Apache-2.0.txt": "https://www.apache.org/licenses/LICENSE-2.0.txt",
    "PortAudio-LICENSE.txt": "https://raw.githubusercontent.com/PortAudio/portaudio/v19.7.0/LICENSE.txt",
    "GCC-RUNTIME-LIBRARY-EXCEPTION-3.1.txt": "https://raw.githubusercontent.com/gcc-mirror/gcc/master/COPYING.RUNTIME",
    "GPL-3.0.txt": "https://raw.githubusercontent.com/gcc-mirror/gcc/master/COPYING3",
    "winpthreads-COPYING.txt": "https://raw.githubusercontent.com/mingw-w64/mingw-w64/master/mingw-w64-libraries/winpthreads/COPYING",
}


def runtime_distributions():
    pending = ["vosk", "sounddevice", "Pillow", "openpyxl"]
    found = {}
    while pending:
        name = canonicalize_name(pending.pop())
        if name in found:
            continue
        dist = metadata.distribution(name)
        found[name] = dist
        for value in dist.requires or ():
            requirement = Requirement(value)
            if requirement.marker is None or requirement.marker.evaluate({"extra": ""}):
                pending.append(requirement.name)
    return found


def fetch_text(url, destination):
    request = urllib.request.Request(url, headers={"User-Agent": "FortniteChestTracker-build/1"})
    with urllib.request.urlopen(request, timeout=45) as response:
        body = response.read(1024 * 1024 + 1)
    if not body or len(body) > 1024 * 1024 or b"<html" in body[:500].lower():
        raise RuntimeError(f"La fuente no devolvió un texto de licencia válido: {url}")
    destination.write_bytes(body)


def collect(output):
    output = Path(output).resolve()
    folder = output / "LICENSES"
    folder.mkdir(parents=True, exist_ok=True)
    records = []
    distributions = runtime_distributions()
    # El bootloader se distribuye; conservar también su excepción de licencia.
    distributions["pyinstaller"] = metadata.distribution("pyinstaller")
    distributions["pyinstaller-hooks-contrib"] = metadata.distribution("pyinstaller-hooks-contrib")
    for name, dist in sorted(distributions.items()):
        target = folder / name
        target.mkdir(exist_ok=True)
        texts = []
        for entry in dist.files or ():
            if any(word in entry.name.lower() for word in LICENSE_WORDS):
                source = Path(dist.locate_file(entry))
                if source.is_file():
                    filename = re.sub(r"[^A-Za-z0-9_.-]", "_", str(entry))
                    shutil.copyfile(source, target / filename)
                    texts.append(f"LICENSES/{name}/{filename}")
        license_name = dist.metadata.get("License-Expression") or dist.metadata.get("License") or "Consultar avisos"
        if not texts and name == "vosk":
            texts = ["LICENSES/Apache-2.0.txt"]
            license_name = "Apache-2.0"
        if not texts:
            raise RuntimeError(f"El wheel de {name} no trae texto de licencia; añade una fuente oficial antes de distribuir.")
        records.append({"name": name, "version": dist.version, "license": license_name, "texts": texts})
    sources = dict(OFFICIAL_TEXTS)
    for filename, url in sources.items():
        fetch_text(url, folder / filename)
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if not python_license.is_file():
        raise RuntimeError("No se encontró LICENSE.txt de la distribución de Python.")
    shutil.copyfile(python_license, folder / "Python-LICENSE.txt")
    for component, source_name in (("Tcl", "tcl8.6"), ("Tk", "tk8.6")):
        source = Path(sys.base_prefix) / "tcl" / source_name / "license.terms"
        destination = folder / f"{component}-license.terms"
        if source.is_file():
            shutil.copyfile(source, destination)
        else:
            project = component.lower()
            url = f"https://raw.githubusercontent.com/tcltk/{project}/core-8-6-branch/license.terms"
            sources[destination.name] = url
            fetch_text(url, destination)
    model_readme = ROOT / "voice_models" / "vosk-model-small-es-0.42" / "README"
    shutil.copyfile(model_readme, folder / "Vosk-model-README.txt")
    (output / "DEPENDENCIES.json").write_text(json.dumps({
        "python": sys.version.split()[0], "distributions": records,
        "license_sources": sources,
        "model": {"name": "vosk-model-small-es-0.42", "license": "Apache-2.0",
                  "source": "https://alphacephei.com/vosk/models",
                  "archive_sha256": "09b239888f633ef2f0b4e09736e3d9936acfd810bc65d53fad45261762c6511f"},
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# Licencias de terceros", "",
             "Los textos completos están en LICENSES/. Las versiones exactas están en DEPENDENCIES.json.", "",
             "La licencia de cada componente se conserva por separado; este inventario no asigna una licencia al proyecto.", "",
             "El inventario incluye dependencias requeridas por Vosk durante la instalación; el ejecutable solo contiene los módulos alcanzados por el contador.", "",
             "| Componente | Versión | Aviso |", "| --- | --- | --- |"]
    for record in records:
        links = ", ".join(f"[texto {i + 1}]({path})" for i, path in enumerate(record["texts"]))
        lines.append(f"| {record['name']} | {record['version']} | {links} |")
    lines += ["", "También se incluyen Python, Tcl/Tk, PortAudio y los avisos del runtime GCC/MinGW.",
              "Vosk y el modelo español: Apache 2.0. Se conserva el README original del modelo y su copyright.",
              "libgcc/libstdc++: GPLv3 con GCC Runtime Library Exception 3.1; winpthreads conserva su aviso propio.",
              "PyInstaller conserva su licencia y la excepción aplicable al bootloader.", ""]
    (output / "THIRD_PARTY_LICENSES.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    collect(parser.parse_args().output)
