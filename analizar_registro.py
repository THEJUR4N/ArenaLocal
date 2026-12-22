"""Regenera un informe desde un archivo de telemetría local ya guardado, sin conexión."""
from argparse import ArgumentParser
from base64 import b64decode
import gzip
import json
from pathlib import Path
import rlbot_flatbuffers as flat
from arena_telemetry import Recorder

MAX_LINE=16*1024*1024
MAX_TOTAL=512*1024*1024

def analizar(entrada, salida, modo, mapa):
    entrada,salida=Path(entrada),Path(salida)
    if not entrada.is_file() or not entrada.name.endswith(".jsonl.gz"):
        raise ValueError("Selecciona un archivo local .jsonl.gz de confianza")
    if entrada.resolve().parent==salida.resolve():
        raise ValueError("Crea una carpeta de salida distinta de la original")
    rec=Recorder(salida, {"mode":modo,"map":mapa,"offline_reanalysis":True})
    total=0
    try:
        with gzip.open(entrada,"rb") as f:
            while True:
                line=f.readline(MAX_LINE+1)
                if not line: break
                total+=len(line)
                if len(line)>MAX_LINE or total>MAX_TOTAL:
                    raise ValueError("Registro excede los límites de análisis")
                row=json.loads(line)
                tipo=row.get("k")
                if tipo=="field":
                    rec.set_field(flat.FieldInfo.unpack(b64decode(row["flatbuffer_b64"],validate=True)))
                elif tipo=="packet":
                    rec.feed(flat.GamePacket.unpack(b64decode(row["flatbuffer_b64"],validate=True)))
        rec.close("reanalisis")
    finally:
        rec.close("error_o_interrupcion")

def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument("entrada",type=Path)
    p.add_argument("--salida",type=Path,required=True)
    p.add_argument("--modo",default="Soccar")
    p.add_argument("--mapa",default="")
    args=p.parse_args()
    analizar(args.entrada,args.salida,args.modo,args.mapa)
    print("Análisis local finalizado en",args.salida)

if __name__=="__main__":
    main()
