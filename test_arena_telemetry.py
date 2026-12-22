import gzip
import json
import tempfile
import unittest
from pathlib import Path

from arena_telemetry import Recorder
import rlbot_flatbuffers as flat

def vec(*v):
    return flat.Vector3(*v)
def field():
    return flat.FieldInfo(boost_pads=[flat.BoostPad(location=vec(0,2000,0),is_full_boost=True)],
                          goals=[flat.GoalInfo(team_num=i,location=vec(0,(-1+2*i)*5120,320)) for i in range(2)])
def car(pid=17, team=0, state=0, jump=False, dodge=False, touch=None, *, x=0, z=500, down=True,
        boost=33, demo=-1, goals=0):
    return flat.PlayerInfo(physics=flat.Physics(location=vec(x,0,z),rotation=flat.Rotator(0,0,3.14159265 if down else 0),
                                               velocity=vec(0,500,0)),
                           score_info=flat.ScoreInfo(goals=goals),
                           hitbox=flat.BoxShape(118,84,36),hitbox_offset=vec(0,0,16),
                           name=f"Car {pid}",player_id=pid,team=team,is_bot=(team==1),
                           air_state=(flat.AirState.OnGround,flat.AirState.Jumping,flat.AirState.DoubleJumping,
                                      flat.AirState.Dodging,flat.AirState.InAir)[state],boost=boost,
                           has_jumped=jump,has_dodged=dodge,dodge_timeout=-1,
                           latest_touch=touch,demolished_timeout=demo)
def pk(f,*,phase=flat.MatchPhase.Active,players=None,score=0,x=0,vz=0,z=590,pads=True,t=None):
    if players is None: players=[car(),car(pid=32,team=1)]
    return flat.GamePacket(players=players,match_info=flat.MatchInfo(seconds_elapsed=f/120 if t is None else t,
                           frame_num=f,game_time_remaining=300-f/120,match_phase=phase),
                           balls=[flat.BallInfo(physics=flat.Physics(location=vec(x,0,z),velocity=vec(0,450,vz)),
                                                shape=flat.SphereShape(180))],
                           teams=[flat.TeamInfo(0,score),flat.TeamInfo(1,0)],
                           boost_pads=[flat.BoostPadState(is_active=pads)])
def touch(f,x=0):
    return flat.Touch(game_seconds=f/120,location=vec(x,0,500),normal=vec(0,0,1),ball_index=0)

class TestRecorder(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.r=Recorder(self.tmp.name,{"mode":"Soccar"})
        self.r.set_field(field())
    def tearDown(self):
        self.r.close()
        self.tmp.cleanup()
    def get(self):
        files=sorted(Path(self.tmp.name).glob("*.jsonl.gz"))
        self.assertTrue(files)
        return [json.loads(s) for p in files for s in gzip.open(p,"rt",encoding="utf-8")]
    def events(self):
        return [x["key"] for x in self.get() if x["k"]=="event"]
    def send(self,f,p,**kw):
        self.r.feed(pk(f,players=[p,car(pid=32,team=1)],**kw))
    def test_two_consecutive_reset_evidence_and_consumption(self):
        self.send(1,car())
        self.send(2,car(state=1,jump=True))
        self.send(3,car(state=4,jump=True))
        self.send(4,car(state=4,touch=touch(4)))
        self.send(5,car(state=3,dodge=True,touch=touch(4)))
        self.send(6,car(state=4,dodge=True,touch=touch(4)))
        self.send(7,car(state=4,touch=touch(7)))
        self.send(8,car(state=3,dodge=True,touch=touch(7)))
        self.r.close("detenido")
        e=self.events()
        self.assertEqual(e.count("reset_ball"),2)
        self.assertEqual(e.count("reset_use"),2)
        self.assertEqual(e.count("touch"),2)
        self.assertTrue(all(x["source"]=="NO CONFIRMADO" for x in self.get() if x.get("key")=="reset_ball"))
    def test_missed_packet_and_ceiling_fall_not_reset(self):
        self.send(1,car())
        self.send(2,car(state=4,touch=touch(2))) # gravity departure, no regain
        self.send(3,car(state=3,dodge=True))
        self.send(5,car(state=4,touch=touch(5))) # missing frame
        self.r.close()
        self.assertNotIn("reset_ball",self.events())
        self.assertEqual(self.get()[-1]["counters"]["frame_jumps"],1)
    def test_roof_touch_or_no_touch_not_reset(self):
        self.send(1,car())
        self.send(2,car(state=1,jump=True))
        self.send(3,car(state=4,touch=touch(3),down=False))
        self.send(4,car(state=3,dodge=True))
        self.send(5,car(state=4))
        self.r.close()
        self.assertNotIn("reset_ball",self.events())
        self.assertIn("dodge_rearmed",self.events())
    def test_wall_touch_not_reset(self):
        self.send(1,car(x=3400),x=3400)
        self.send(2,car(state=3,dodge=True,x=3400),x=3400)
        self.send(3,car(state=4,touch=touch(3,3400),x=3400),x=3400)
        self.r.close()
        self.assertNotIn("reset_ball",self.events())
    def test_raw_unpack_and_end(self):
        from base64 import b64decode
        self.send(44,car(),pads=True)
        self.send(45,car(goals=1),pads=False,score=1)
        self.send(46,car(goals=1),phase=flat.MatchPhase.Ended,score=1)
        self.send(47,car(goals=1),phase=flat.MatchPhase.Ended,score=1)
        data=self.get()
        raw=[x for x in data if x["k"]=="packet"]
        self.assertEqual(len(raw),3)
        restored=flat.GamePacket.unpack(b64decode(raw[1]["flatbuffer_b64"]))
        self.assertEqual(restored.players[0].player_id,17)
        self.assertEqual(restored.teams[0].score,1)
        self.assertEqual(data[-1]["reason"],"Ended")
        self.assertTrue(data[-1]["completed"])
        self.assertIn("stat_goals",self.events())
        self.assertIn("pad_off",self.events())
        self.assertNotIn("pad_candidate",self.events())
    def test_progressive_partial_read_and_new_match(self):
        import zlib
        self.r.feed(pk(200))
        self.r.flush()
        buf=zlib.decompressobj(31).decompress(self.r.path.read_bytes())
        self.assertIn(b'"k":"packet"',buf)
        self.r.feed(pk(1))
        self.r.feed(pk(2,phase=flat.MatchPhase.Ended))
        self.assertEqual(len(list(Path(self.tmp.name).glob("*.txt"))),2)
        self.assertTrue(any(x.get("reason")=="reinicio_sin_Ended" for x in self.get()))
    def test_configuration_disambiguates_factory_bot_false_flag(self):
        custom=flat.PlayerConfiguration(variety=flat.CustomBot(agent_id="test/custom"),team=1,player_id=32)
        factory=flat.PlayerConfiguration(variety=flat.PsyonixBot(name="Factory"),team=0,player_id=17)
        self.r.set_match_config(flat.MatchConfiguration(player_configurations=[factory,custom]))
        self.send(1,car())
        self.r.close()
        items={e["id"]:e for e in self.get() if e.get("key")=="roster"}
        self.assertFalse(items[17]["is_bot_flag"])
        self.assertEqual(items[17]["participant_type"],"bot de fábrica")
        self.assertEqual(items[32]["participant_type"],"bot RLBot")

    def test_early_rearm_preserved_but_attachment_midair_is_not(self):
        self.send(30,car(state=4,dodge=True))
        self.send(31,car(state=4,touch=touch(31))) # joined mid-flight, no complete history
        self.send(32,car())
        self.send(33,car(state=1,jump=True))
        self.send(34,car(state=4,touch=touch(34)))
        self.r.close()
        self.assertEqual(self.events().count("reset_ball"),1)

    def test_native_60hz_stream_still_detects_reset(self):
        for i in range(2,30,2):
            self.send(i,car())
        self.send(30,car(state=1,jump=True))
        self.send(32,car(state=4,jump=True))
        self.send(34,car(state=4,touch=touch(33)))
        self.send(36,car(state=3,dodge=True,touch=touch(33)))
        self.r.close()
        self.assertEqual(self.events().count("reset_ball"),1)
        self.assertEqual(self.events().count("reset_use"),1)

    def test_inactive_does_not_create_empty_match(self):
        self.r.feed(pk(1,phase=flat.MatchPhase.Inactive))
        self.assertFalse(list(Path(self.tmp.name).iterdir()))

if __name__=="__main__":
    unittest.main()
