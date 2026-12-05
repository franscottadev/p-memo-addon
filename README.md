<p align="center">
  <img src="docs/img/hero.png" alt="memo-bridge" width="100%">
</p>

<h1 align="center">memo-bridge</h1>
<p align="center">Una sola memoria para ChatGPT, Claude y Claude Code.<br>Tu vault de <a href="https://github.com/jagoff/memo">memo</a> sigue siendo el principal; Google Drive es el buzón.</p>

> **Estado:** v0.2.3, 37 tests unitarios y el instalador + asistente probados de punta a punta contra `memo` real en un vault aislado.
> Falta validarlo con Google Drive for Desktop real y con los conectores de ChatGPT/Claude. Ver [Pendiente](#pendiente).

## Instalación

Un solo comando. Necesita macOS (Apple Silicon, igual que memo):

```bash
curl -fsSL https://raw.githubusercontent.com/franscottadev/p-memo-addon/v0.2.3/install.sh | bash
```

Ábrelo en **Terminal** (o iTerm), no en la entrada de otra herramienta: el asistente necesita una terminal interactiva.

**Se instala como un comando global**, igual que `memo`: queda en `~/.local/bin/memo-bridge` y lo ejecutas desde cualquier carpeta de tu terminal, sin activar nada ni estar dentro del repo. Corre en su propio entorno aislado (`uv tool` o `pipx`), así que no ensucia el Python del sistema ni tu entorno de memo.

```bash
memo-bridge            # asistente si falta configurar, estado si ya está listo
memo-bridge --version
```

Si el comando no se encuentra, abre una terminal nueva o agrega `~/.local/bin` a tu `PATH`.

```mermaid
flowchart TD
    A([curl ... install.sh]) --> B{¿memo instalado?}
    B -- sí --> C[Se acopla a tu memo y a tu vault<br/>no instala, no actualiza, no borra]
    B -- no --> D[Explica qué hace el instalador de memo<br/>y pide tu OK]
    D -- sí --> E[curl ... jagoff/memo v4.16.0 install.sh]
    D -- no --> X([Termina: memo es requisito])
    E --> C
    C --> F[Instala memo-bridge aislado<br/>uv tool / pipx]
    F --> G[Asistente: memo-bridge setup]
    G --> H[1 Conecta con tu vault]
    H --> I[2 Google Drive<br/>detecta o instala con brew]
    I --> J[3 Oculta proyectos privados]
    J --> K[4 Elige lo de CORE.md]
    K --> L[5 Activa el LaunchAgent]
    L --> M[6 Copia las instrucciones<br/>para ChatGPT y Claude]
    M --> N[7 Prueba rápida]
```

El asistente te guía en cada paso; **Enter acepta lo recomendado**. Córrelo en una terminal normal (Terminal/iTerm): necesita interacción y no funciona desde el `!` de Claude Code. Puedes repetirlo cuando quieras con `memo-bridge setup`.
Sin terminal interactiva (o con `--yes`) usa valores seguros: no publica el catálogo ni comparte nada.

### Qué necesitas (planes y conectores)

| Cliente | ¿Funciona? |
|---|---|
| **Claude Code** (en tu Mac) | Sí, sin Drive: usa memo directo. |
| **ChatGPT** | **No con el plan Free**: el conector de Google Drive no está disponible en ese plan. Necesitas un plan de pago que lo incluya. |
| **Claude** (web/app) | Necesita el conector de Google Drive activo; revisa que tu plan lo incluya. |

- Sin conector de Drive, ChatGPT o Claude no pueden leer `memo-share/`. El texto de `memo-bridge instructions` hace que el chat avise que falta el conector y siga sin inventar tus memorias.
- Los conectores de Drive suelen ser de lectura y búsqueda. Si el tuyo no puede crear archivos, la lectura funciona pero el buzón de notas y pedidos desde el chat no (ver [Pendiente](#pendiente)).
- El conector lo activas tú, una vez, en los ajustes de cada app; el chat no puede crearlo solo.

### Tu vault está a salvo
- memo-bridge **solo lee** tu vault y se acopla al `memo` que ya tienes: nunca ejecuta `init`, `migrate`, `reindex`, `restore` ni cambia su configuración.
- Lo único que escribe en memo son las notas de cuarentena que crea él mismo (`staging` + `src:<cliente>`), y solo esas puede aceptar o borrar. Cualquier otra memoria es intocable (hay tests que lo comprueban).
- `memo-bridge uninstall` lo quita todo en un paso (LaunchAgent, hook, estado y el propio comando); **tu memo y tu vault no se tocan**.

### Variables útiles del instalador
| Variable | Efecto |
|---|---|
| `MEMO_BRIDGE_YES=1` | No pregunta (usa los valores por defecto) |
| `MEMO_BRIDGE_SKIP_WIZARD=1` | Instala pero no abre el asistente |
| `MEMO_BRIDGE_VERSION=0.2.3` | Versión a instalar |
| `MEMO_BRIDGE_SPEC=<ruta o git+url>` | Instala desde otra fuente (desarrollo) |
| `MEMO_DATA_DIR=<ruta>` | Si memo falta, vault donde lo instala el instalador de memo |

### Actualizar y desinstalar
```bash
memo-bridge update          # última versión publicada (o --version 0.2.4)
memo-bridge doctor          # diagnóstico con el arreglo de cada problema
memo-bridge uninstall
```

## El problema

Usas ChatGPT en el celular, ChatGPT en el navegador, Claude en el navegador y Claude Code en la consola.
Cada uno sabe cosas distintas de ti. memo ya guarda tu memoria localmente, pero solo Claude Code la ve.

## La idea

No exponemos memo a internet. Los agentes ya saben leer y crear archivos en Google Drive con tu cuenta,
así que **Drive hace de buzón** y la Mac decide qué sube y qué entra.

<p align="center"><img src="docs/img/architecture.svg" alt="Arquitectura" width="100%"></p>

| Dirección | Qué pasa | Quién decide |
|---|---|---|
| **Mac → Drive** (leer) | Se publican `CORE.md`, `PROJECTS.md` y `out/<proyecto>.md` | Tú, por proyecto |
| **Drive → Mac** (escribir) | Las notas nuevas entran a **cuarentena** | Tú, con `inbox accept/reject` |
| **Claude Code** | Sigue usando memo local por stdio, sin Drive | n/a |

## Flujos

### Leer desde el celular o la web

```mermaid
sequenceDiagram
    actor Tú
    participant IA as ChatGPT / Claude
    participant D as Google Drive (memo-share)
    participant M as Mac · memo-bridge
    Tú->>IA: "¿qué decidimos en el proyecto X?"
    IA->>D: lee CORE.md y PROJECTS.md
    alt out/X.md existe (shared)
        IA->>D: lee out/X.md
        IA-->>Tú: responde con tus memorias
    else X está not-shared
        IA-->>Tú: "X no está compartido. ¿Lo traigo?"
        Tú->>IA: sí
        IA->>D: crea inbox/requests/share-X.md
        M->>D: detecta el pedido (en la próxima sincronización)
        M->>D: pasa X a shared y publica out/X.md
        Tú->>IA: "ya, pregunta de nuevo" (cuando la Mac haya sincronizado)
    end
```

Un proyecto marcado `hidden` no aparece en el catálogo y su pedido se rechaza.
Un proyecto compartido **vuelve a privado a los 7 días**; volver a pedirlo renueva el plazo.

### Guardar desde el celular o la web

```mermaid
sequenceDiagram
    actor Tú
    participant IA as ChatGPT / Claude
    participant D as Google Drive
    participant M as Mac · memo-bridge
    participant V as memo (vault main)
    Tú->>IA: "recuerda esto: ..."
    IA->>D: crea inbox/chatgpt-tema.md (archivo nuevo)
    M->>D: ingest: valida tamaño y formato, redacta secretos
    M->>V: memo save (tags staging + _uncertain)
    Note over V: fuera del recall automático
    Tú->>M: memo-bridge inbox
    alt apruebas
        Tú->>M: inbox accept ID --project P
        M->>V: quita staging, asigna proyecto
    else descartas
        Tú->>M: inbox reject ID
        M->>V: memo delete
    end
```

### Estados de un proyecto

```mermaid
stateDiagram-v2
    [*] --> not_shared: por defecto
    not_shared --> shared: pedido desde el chat o `projects share`
    shared --> not_shared: `unshare` o TTL de 7 días
    not_shared --> hidden: `projects hide`
    shared --> hidden: `projects hide`
    hidden --> not_shared: `projects unhide`
    note right of hidden: invisible en PROJECTS.md y no se puede pedir
```

## Cuándo sincroniza

La Mac no sondea todo el tiempo. Revisa la carpeta de Drive (pedidos y notas nuevas) en estos momentos:

```mermaid
flowchart LR
    A[Inicias sesión en la Mac] --> S((memo-bridge sync))
    B[09:00 y 18:00<br/>LaunchAgent] --> S
    C[Abres una sesión de Claude Code<br/>hook SessionStart, máx. 1 vez cada 3 h] --> S
    D[memo-bridge sync<br/>a mano] --> S
    S --> E[aplica pedidos share/unshare]
    S --> F[mete notas nuevas a cuarentena]
    S --> G[actualiza lo compartido en Drive]
```

- Si la Mac dormía a la hora programada, macOS lo corre al despertar.
- Un pedido hecho desde el celular espera a la próxima de esas pasadas. Es el costo de no tener un servidor siempre activo.
- El hook de Claude Code (`memo-bridge hooks install`) solo lanza la pasada **en segundo plano** y no retrasa el inicio de la sesión.
- Claude Desktop, Codex y ChatGPT Desktop no tienen un gancho equivalente que conozcamos; en ellos manda el LaunchAgent.

## Seguridad

<p align="center"><img src="docs/img/security-layers.svg" alt="Capas de seguridad" width="100%"></p>

- **Nada sale por defecto.** `CORE.md` solo contiene las memorias que tú eliges (la selección se guarda en el estado del bridge, no se marca nada en tu vault). El catálogo `PROJECTS.md` no se publica hasta `projects confirm`.
- **Nada entra sin tu revisión.** Una nota remota nunca modifica memorias existentes ni llega al main sin `accept`.
- **Secretos.** Se redactan en ambos sentidos (tokens, claves privadas, `password=`, URLs con credenciales). Las memorias de tipo `secret` no salen nunca.
- **Prompt injection.** El contenido de Drive se trata como dato. La cuarentena usa `_uncertain`, que memo excluye del recall automático.
- **Riesgo que se acepta:** lo que compartes lo ve Google y lo leen OpenAI/Anthropic. La aprobación de pedidos es automática salvo `hidden`; marca como `hidden` todo lo de clientes o privado.

## Comandos

| Comando | Para qué |
|---|---|
| `setup` | Asistente guiado (también se abre con `memo-bridge` a secas la primera vez) |
| `init` | Atajo no interactivo de `setup` |
| `doctor` | Diagnóstico de memo, vault, Drive, LaunchAgent y estado |
| `update` / `uninstall` | Actualizar el tag / desinstalar sin tocar tu vault |
| `status` | Estado, proyectos compartidos, notas pendientes |
| `projects list \| share \| unshare \| hide \| unhide \| confirm` | Control por proyecto |
| `core list \| add \| remove <id>` | Curar `CORE.md` (se guarda en el estado del bridge) |
| `sync` (alias `run`) | Sincroniza ahora: publica a Drive y recoge pedidos y notas |
| `export` / `ingest` | Pasos sueltos: solo publicar / solo recoger |
| `--help` | Lista de comandos; también `memo-bridge <comando> --help` |
| `tick [--background] [--max-age MIN]` | Disparador silencioso: sincroniza solo si pasó el tiempo mínimo (lo usa el hook) |
| `hooks install \| uninstall \| status` | Hook SessionStart de Claude Code |
| `inbox [list] \| accept <id> [--project P] \| reject <id>` | Revisar cuarentena |
| `pause [--resume]` | Detener export e ingest |
| `instructions` | Texto para pegar en los Projects |

## Estructura en Drive

```
memo-share/
├── CORE.md                  protocolo para el agente + las memorias que elegiste
├── PROJECTS.md              catálogo (solo nombres y conteos)
├── out/<proyecto>.md        solo proyectos shared
├── inbox/                   notas nuevas de los agentes
│   └── requests/            share-X.md / unshare-X.md
└── processed/               lo ya ingerido
```

## Rendimiento

- **Mac:** el export es incremental por hash y el ingest es liviano; no toca el recall de memo.
- **Clientes:** cada lectura es una llamada al conector de Drive. No está medido; mi estimación es +1 a 4 s por consulta.
- **Primer pedido de un proyecto:** espera a la próxima sincronización de la Mac (ver [Cuándo sincroniza](#cuándo-sincroniza)); puede tardar horas. Para acelerarlo, abre Claude Code o ejecuta `memo-bridge sync`.
- Con la Mac apagada, **la lectura de lo ya compartido sigue funcionando**; las notas nuevas esperan.

## Pendiente

- Probar con Google Drive for Desktop real y con ChatGPT y Claude reales (permiso de escritura a Drive según tu plan; ChatGPT Free no tiene el conector de Drive).
- Probar a mano el camino "memo no instalado" del instalador (descarga ~1 GB) y la instalación del LaunchAgent real.
- Medir latencia y calidad de búsqueda con ~20 consultas reales.
- Redacción de secretos con patrones propios; evaluar `memo/redact.py`.
- Fase 2, solo si Drive no alcanza: bridge MCP en vivo con OAuth y túnel.

## Desarrollo

```bash
python3 -m unittest discover -s . -p "test_*.py" -t .
```

Imágenes: `docs/img/*.svg` están en el repo; `docs/img/hero.png` se genera con los prompts de [`docs/higgsfield-prompts.md`](docs/higgsfield-prompts.md).
