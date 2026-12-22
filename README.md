# Arena Local — análisis de partidas

<img src="logo.svg" width="88" alt="Logo independiente de Arena Local">

Proyecto personal de JUR4N para experimentar con datos de partidos, registrar eventos y estudiar el comportamiento de jugadores y bots en Rocket League® en partidas privadas **locales y sin conexión**.

Este repositorio contiene la **edición pública reducida del registrador y analizador de telemetría**. No es el programa de escritorio completo ni incluye un bot jugable. Se puede ejecutar y probar sin tener instalado el juego.

## Qué hace

- Conserva paquetes suministrados al registrador en un archivo NDJSON comprimido, incluyendo duplicados etiquetados, además de una crónica legible.
- Registra las fases, los cambios de marcador, toques, entradas reportadas, cambios de estado aéreo, bajas y reapariciones.
- Calcula distancias, aceleraciones y variaciones de velocidad a partir de muestras, sin afirmar causas no observadas.
- Distingue hechos directos, cálculos y posibles eventos (por ejemplo, un candidato a reset aéreo o un patrón compatible con Musty).
- Permite generar una demostración sintética y regenerar un informe a partir de un archivo de telemetría local existente.

## Requisitos

Python 3.11 o posterior y la dependencia `rlbot-flatbuffers==0.19.0`. Se probó con Python 3.14 usando esa versión del SDK.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python demo.py --salida salida-demo
.venv\Scripts\python -m unittest -v
```

En otros sistemas, sustituye `.venv\Scripts\python` por `.venv/bin/python`.

La demo genera datos completamente inventados, finaliza con un marcador de prueba y guarda el informe TXT y el registro JSONL.GZ. No abre un juego ni usa una conexión de red. La prueba no demuestra habilidad del bot ni calidad de gráficos.

### Regenerar un informe local

Si tienes un archivo `.jsonl.gz` generado con el esquema `arena-telemetria/1`, puedes volver a analizarlo:

```powershell
.venv\Scripts\python analizar_registro.py "ruta/a/partida.jsonl.gz" --salida salida-reanalisis
```

Elige un archivo de tu propiedad y de confianza. El analizador exige una carpeta diferente de la carpeta original, impone límites de lectura, y no carga perfiles, configuraciones de comandos ni archivos de repetición. No conecta al juego. Puedes indicar `--modo` y `--mapa` para ajustar el análisis geométrico; no se reutiliza la configuración privada de una partida.

## Límites y privacidad

`DIRECTO` significa estado entregado por la API; `CALCULADO`, derivación numérica; `NO CONFIRMADO`, indicios compatibles que necesitan revisión manual. No hay eventos confirmados de cuatro ruedas en el balón ni etiqueta oficial de Musty. Puede haber huecos en la captura. El registro de boost no equivale a consumo exacto; los FPS gráficos y el rango competitivo no se deducen de la cadencia de paquetes.

La edición pública no arranca ni modifica Rocket League, no envía entradas al juego, no desactiva protecciones, no crea servidores y no incluye código para partidas en línea. El registrador solo procesa objetos ya suministrados por el usuario. Los ejemplos son sintéticos.

Los datos reales pueden contener nombres de jugadores, tiempos, configuraciones, posiciones, entradas y otra información de partido. Mantén los archivos de salida de forma local; **no los subas al repositorio**. El repositorio no incluye partidas, informes de pruebas privados, ejecutables, modelos ni activos del juego.

## Contexto del proyecto de portafolio

La aplicación privada Arena Local se diseñó para facilitar la configuración de partidas locales, las pruebas controladas de bots y la telemetría. JUR4N definió requisitos, dirección, comportamiento esperado, decisiones de interfaz y validaciones durante partidas. Se iteró a partir de observaciones de defensa, saques, recuperación aérea y posesión. La edición pública aísla el componente de análisis porque la aplicación privada también depende de herramientas, bots y recursos externos cuya distribución no se presume autorizada. No se promete una implementación universal de las funciones privadas ni un rango competitivo.

El código se implementó con asistencia de inteligencia artificial mediante ChatGPT. La revisión y las decisiones del proyecto corresponden a JUR4N.

## Dependencias y marcas

- [RLBot / rlbot-flatbuffers](https://github.com/RLBot/flatbuffers-python), MIT. Se instala como dependencia independiente; no se incluye su código ni binarios.
- Documentación de referencia: [esquema de datos](https://github.com/RLBot/flatbuffers-schema), [documentación de juego RLBot v5](https://wiki.rlbot.org/v5/botmaking/game-data/).

Rocket League y RLBot se mencionan de forma descriptiva. Proyecto de aficionados independiente, no oficial ni afiliado, aprobado o patrocinado por sus respectivos titulares u OpenAI. El icono SVG es un diseño independiente y no reproduce las marcas mencionadas.

No se concede una licencia de código abierto sobre este repositorio sin elección expresa del titular. Las dependencias conservan sus propias licencias. El código se presenta como muestra de portafolio, sin garantía de funcionamiento en todo entorno.
