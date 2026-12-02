# Publicar en GitHub

Destino acordado: repositorio público `ShamitoFlip/FortniteChestTracker`.
La cuenta debe autorizar la operación: conocer su enlace público no permite
crear repositorios, subir código ni adjuntar ejecutables.

## Antes de subir

El archivo `.gitignore` excluye Excel, SQLite, capturas, vídeos, datasets,
preferencias, entornos y compilaciones. No se borran esos archivos locales.
Después de preparar los cambios, audita los archivos de Git:

```powershell
git add --all
python scripts/audit_publication.py
git diff --cached --stat
```

La auditoría busca archivos locales y patrones comunes de credenciales sin
mostrar sus valores. No sustituye la revisión del contenido que se comparte.

## Autorizar y publicar el código

Con [GitHub CLI](https://cli.github.com/) instalado, desde el proyecto:

```powershell
gh auth login --hostname github.com --git-protocol https --web --scopes workflow
gh auth status
gh repo create ShamitoFlip/FortniteChestTracker --public --description "Contador flotante de cofres por voz y atajo para Windows"
git remote -v
git push --set-upstream origin main
```

El proyecto preparado ya tiene `origin` apuntando al repositorio indicado. En
otra copia, configura esa URL antes de subir. Si el repositorio existe, revisa
su contenido; no reemplaces su historia ni utilices `--force`.
El permiso `workflow` permite subir el archivo de GitHub Actions. Si una sesión
anterior no lo tiene, usa `gh auth refresh --hostname github.com --scopes workflow`.
La contraseña o token se introducen únicamente en el flujo oficial de GitHub.

## Adjuntar la aplicación

El ZIP se genera siguiendo [DISTRIBUCION.md](DISTRIBUCION.md); el `.exe` no se
añade a Git. Adjunta el ZIP completo y su checksum a una Release:

```powershell
gh release create v0.1.0 --repo ShamitoFlip/FortniteChestTracker --title "v0.1.0 - Contador de cofres" --prerelease --notes-file docs/RELEASE_NOTES.md dist/releases/FortniteChestTracker-0.1.0-windows-x64.zip dist/releases/FortniteChestTracker-0.1.0-windows-x64.zip.sha256
```

La primera compilación local fue bloqueada al arrancar por el control de
aplicaciones de Windows. Su paquete debe conservar `not_validated` en
`BUILD_INFO.json` y describirse como compilado, sin validación de ejecución.
No se cambia la protección de Windows para probarlo. GitHub Actions ofrece un
entorno separado que exige su diagnóstico; solo un resultado observado permite
afirmar que esa compilación pasó la prueba.

Tras publicar, comprueba que el repositorio no contiene datos personales y que
los archivos adjuntos son los correspondientes al commit y checksum elegidos.
