<p align="center">
  <img src="docs/img/hero.png" alt="memo-bridge" width="100%">
</p>

<h1 align="center">memo-bridge</h1>
<p align="center">Una sola memoria para ChatGPT, Claude y Claude Code.<br>Tu vault de <a href="https://github.com/jagoff/memo">memo</a> sigue siendo el principal; Google Drive es el buzón.</p>

> **Estado:** v0.1.0, probado con tests unitarios (16) y un flujo de punta a punta contra `memo` en un directorio aislado.
> Falta validarlo con Google Drive for Desktop real y con los conectores de ChatGPT/Claude. Ver [Pendiente](#pendiente).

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
        M->>D: detecta el pedido (~90 s)
        M->>D: pasa X a shared y publica out/X.md
        Tú->>IA: "ya, pregunta de nuevo" (~2 min)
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
    note right of hidden: invisible en PROJECTS.md\ny no se puede pedir
```

## Seguridad

<p align="center"><img src="docs/img/security-layers.svg" alt="Capas de seguridad" width="100%"></p>

- **Nada sale por defecto.** `CORE.md` solo contiene lo que etiquetas `share:core`. El catálogo `PROJECTS.md` no se publica hasta `projects confirm`.
- **Nada entra sin tu revisión.** Una nota remota nunca modifica memorias existentes ni llega al main sin `accept`.
- **Secretos.** Se redactan en ambos sentidos (tokens, claves privadas, `password=`, URLs con credenciales). Las memorias de tipo `secret` no salen nunca.
- **Prompt injection.** El contenido de Drive se trata como dato. La cuarentena usa `_uncertain`, que memo excluye del recall automático.
- **Riesgo que se acepta:** lo que compartes lo ve Google y lo leen OpenAI/Anthropic. La aprobación de pedidos es automática salvo `hidden`; marca como `hidden` todo lo de clientes o privado.

## Instalación

```bash
# 1. Instala Google Drive for Desktop (aparece en ~/Library/CloudStorage/GoogleDrive-*)
# 2. Instala el addon
cd p-memo-addon && python3 -m pip install -e .

# 3. Inicializa (detecta el vault vía `memo doctor` y la carpeta de Drive)
memo-bridge init

# 4. Decide qué nombres de proyecto pueden verse
memo-bridge projects list
memo-bridge projects hide <proyecto-de-cliente-o-privado>
memo-bridge projects confirm          # publica el catálogo

# 5. (opcional) elige qué va en CORE.md
memo-bridge core add <id-de-memoria>

# 6. Pega esto en las instrucciones de tu Project de ChatGPT y de Claude (con el conector de Drive)
memo-bridge instructions

# 7. (opcional) scheduler
cp launchd/com.fran.memo-bridge.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.fran.memo-bridge.plist
```

Sin `pip install` puedes usar `python3 -m memo_bridge.cli <comando>`.

## Comandos

| Comando | Para qué |
|---|---|
| `init` | Crea la estructura, detecta vault y Drive, exporta lo mínimo |
| `status` | Estado, proyectos compartidos, notas pendientes |
| `projects list \| share \| unshare \| hide \| unhide \| confirm` | Control por proyecto |
| `core list \| add \| remove <id>` | Curar `CORE.md` |
| `export` / `ingest` / `run` | Pasos manuales; `run` es un tick del scheduler |
| `inbox [list] \| accept <id> [--project P] \| reject <id>` | Revisar cuarentena |
| `pause [--resume]` | Detener export e ingest |
| `instructions` | Texto para pegar en los Projects |

## Estructura en Drive

```
memo-share/
├── CORE.md                  protocolo para el agente + lo etiquetado share:core
├── PROJECTS.md              catálogo (solo nombres y conteos)
├── out/<proyecto>.md        solo proyectos shared
├── inbox/                   notas nuevas de los agentes
│   └── requests/            share-X.md / unshare-X.md
└── processed/               lo ya ingerido
```

## Rendimiento

- **Mac:** el export es incremental por hash y el ingest es liviano; no toca el recall de memo.
- **Clientes:** cada lectura es una llamada al conector de Drive. No está medido; mi estimación es +1 a 4 s por consulta.
- **Primer pedido de un proyecto:** ~1 a 2 min (poll de 90 s + sincronización de Drive). Requiere la Mac prendida.
- Con la Mac apagada, **la lectura de lo ya compartido sigue funcionando**; las notas nuevas esperan.

## Pendiente

- Probar con Google Drive for Desktop real y con ChatGPT y Claude reales (permiso de escritura a Drive según tu plan).
- Medir latencia y calidad de búsqueda con ~20 consultas reales.
- Redacción de secretos con patrones propios; evaluar `memo/redact.py`.
- Fase 2, solo si Drive no alcanza: bridge MCP en vivo con OAuth y túnel.

## Desarrollo

```bash
python3 -m unittest discover -s tests
```

Imágenes: `docs/img/*.svg` están en el repo; `docs/img/hero.png` se genera con los prompts de [`docs/higgsfield-prompts.md`](docs/higgsfield-prompts.md).
# p-memo-addon
