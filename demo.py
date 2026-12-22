"""Ejemplo reproducible: genera una partida sintética sin abrir ni conectar un juego."""
from argparse import ArgumentParser
from pathlib import Path
import rlbot_flatbuffers as flat
from arena_telemetry import Recorder

def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument("--salida", type=Path, default=Path("salida-demo"))
    args=p.parse_args()
    r=Recorder(args.salida, {"mode":"Soccar","synthetic":True})
    def v(x=0,y=0,z=0): return flat.Vector3(x,y,z)
    r.set_field(flat.FieldInfo(goals=[
        flat.GoalInfo(team_num=0, location=v(y=-5120,z=320)),
        flat.GoalInfo(team_num=1, location=v(y=5120,z=320))]))
    try:
        for frame in range(1,241):
            end=frame==240
            score=int(frame>=180)
            t=frame/120
            cars=[
                flat.PlayerInfo(name="Participante A",player_id=1,team=0,
                    physics=flat.Physics(location=v(y=500*t,z=17)),score_info=flat.ScoreInfo(goals=score)),
                flat.PlayerInfo(name="Participante B",player_id=2,team=1,is_bot=True,
                    physics=flat.Physics(location=v(y=-300*t,z=17))),
            ]
            r.feed(flat.GamePacket(players=cars,
                match_info=flat.MatchInfo(seconds_elapsed=t,frame_num=frame,
                    game_time_remaining=300-t,
                    match_phase=flat.MatchPhase.Ended if end else flat.MatchPhase.Active),
                balls=[flat.BallInfo(physics=flat.Physics(location=v(y=600*t,z=92)),shape=flat.SphereShape(180))],
                teams=[flat.TeamInfo(0,score),flat.TeamInfo(1,0)]))
    finally:
        r.close("demo")
    print("Datos de ejemplo sintético en",args.salida)

if __name__=="__main__":
    main()
