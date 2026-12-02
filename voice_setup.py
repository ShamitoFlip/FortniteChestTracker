"""Descarga explícita del modelo español oficial; nunca se envía audio."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import urllib.request
import zipfile

from app_paths import resource_root

ROOT=resource_root()
MODEL_NAME='vosk-model-small-es-0.42'
MODEL_URL='https://alphacephei.com/vosk/models/'+MODEL_NAME+'.zip'
DEFAULT_MODEL=ROOT/'voice_models'/MODEL_NAME


def model_ready(path):
    path=Path(path)
    return (path/'am/final.mdl').is_file() and (path/'conf/model.conf').is_file()


def install_model(destination=DEFAULT_MODEL,progress=print):
    destination=Path(destination).resolve()
    if destination.exists():
        if model_ready(destination):return destination
        raise ValueError('Ya existe una carpeta de modelo incompleta; no se sobrescribe')
    with tempfile.TemporaryDirectory(prefix='fortnite-voice-download-') as temporary:
        folder=Path(temporary);archive=folder/'model.zip'
        progress('Descargando modelo español oficial. Esta descarga no contiene audio del usuario.')
        request=urllib.request.Request(MODEL_URL,headers={'User-Agent':'FortniteChestTracker-Voice/1'})
        with urllib.request.urlopen(request,timeout=60) as response,archive.open('wb') as output:
            size=0
            while True:
                chunk=response.read(1024*1024)
                if not chunk:break
                size+=len(chunk)
                if size>100*1024*1024:raise ValueError('Descarga inesperadamente grande')
                output.write(chunk)
        unpacked=folder/'unpacked';unpacked.mkdir()
        with zipfile.ZipFile(archive) as bundle:
            if sum(info.file_size for info in bundle.infolist())>350*1024*1024:
                raise ValueError('Contenido del modelo inesperadamente grande')
            for info in bundle.infolist():
                target=(unpacked/info.filename).resolve()
                if not target.is_relative_to(unpacked):raise ValueError('Ruta inválida dentro del modelo')
                if (info.external_attr>>16)&0o170000==0o120000:raise ValueError('El modelo contiene enlaces inesperados')
            bundle.extractall(unpacked)
        source=unpacked/MODEL_NAME
        if not model_ready(source):raise ValueError('El archivo no contiene un modelo español válido')
        destination.parent.mkdir(parents=True,exist_ok=True)
        shutil.copytree(source,destination)
        (destination/'tracker_download.json').write_text(json.dumps({'source':MODEL_URL,
            'archive_sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),
            'note':'Hash registrado de la descarga HTTPS; no es una precisión de reconocimiento.'},indent=2),encoding='utf-8')
    progress('Modelo local preparado.')
    return destination


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--destination',type=Path,default=DEFAULT_MODEL)
    args=parser.parse_args()
    try:print(install_model(args.destination));return 0
    except (OSError,ValueError,zipfile.BadZipFile) as exc:print('Modelo de voz: '+str(exc));return 1

if __name__=='__main__':raise SystemExit(main())
