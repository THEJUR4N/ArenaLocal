"""RLBot v5: archivo íntegro de paquetes recibidos y crónica con procedencia."""
from base64 import b64encode
from collections import Counter, deque
from datetime import datetime
from gzip import GzipFile
from itertools import combinations
from json import dumps
from math import cos, sin, dist, isfinite
from pathlib import Path
from time import monotonic
from uuid import uuid4

PHASES = ("Inactivo","Cuenta regresiva","Saque","En juego","Gol","Repetición","Pausa","Terminado")
AIR = ("superficie","salto","doble salto","dodge","aire")
LIVE = {2, 3}
STATS = ("score","goals","own_goals","assists","saves","shots","demolitions")
STAT_ES = ("puntos","goles","autogoles","asistencias","salvadas","tiros","demoliciones")
SCHEMA = "arena-telemetria/1"
SOURCE = "RLBot v5 / rlbot_flatbuffers 0.19"
CONTROLS = ("throttle","steer","pitch","yaw","roll","jump","boost","handbrake","use_item")

def xyz(v):
    return (v.x,v.y,v.z)

def rot(v):
    return (v.pitch,v.yaw,v.roll)

def dot(a,b):
    return sum(x*y for x,y in zip(a,b))

def sub(a,b):
    return tuple(x-y for x,y in zip(a,b))

def label(v):
    return str(v).replace("\r"," ").replace("\n"," ").replace("\t"," ")

def fmt(v):
    return "(" + ", ".join(f"{x:.1f}" for x in v) + ")"

def angle(a,b):
    return ((a-b+3.14159265)%6.28318530)-3.14159265

def kinematics(p,prev,dt):
    direct = {"p":xyz(p.location),"v":xyz(p.velocity),"rot":rot(p.rotation),"w":xyz(p.angular_velocity)}
    acc = tuple(round(d/dt,2) for d in sub(direct["v"],prev)) if prev is not None and dt else None
    return direct, acc

def encoded(obj):
    return b64encode(obj.pack()).decode("ascii")

def underside(player,touch):
    p,y,r = rot(player.physics.rotation)
    f=(cos(p)*cos(y),cos(p)*sin(y),sin(p))
    right=(cos(y)*sin(p)*sin(r)-cos(r)*sin(y),
           sin(y)*sin(p)*sin(r)+cos(r)*cos(y),-cos(p)*sin(r))
    up=(-cos(r)*cos(y)*sin(p)-sin(r)*sin(y),
        -cos(r)*sin(y)*sin(p)+sin(r)*cos(y),cos(p)*cos(r))
    q=sub(xyz(touch.location),xyz(player.physics.location))
    nx=dot(xyz(touch.normal),up)
    front,side,vertical=dot(q,f),dot(q,right),dot(q,up)
    h=player.hitbox
    if min(h.length,h.width,h.height)<=0:
        return None
    o=player.hitbox_offset
    if nx>-.64 or abs(front-o.x)>h.length*.5+24 or abs(side-o.y)>h.width*.5+22:
        return None
    if not o.z-h.height*.5-42<=vertical<=o.z+10:
        return None
    return [round(nx,3),round(front,1),round(side,1),round(vertical,1)]

class Recorder:
    """Solo observación. El observador opera fuera del hilo de interfaz/partida."""
    def __init__(self,directory,metadata=None):
        self.directory=Path(directory)
        self.meta=dict(metadata or {})
        self.field=None
        self.configured={}
        self.field_key=None
        self.goals=[]
        self.pads=[]
        self.raw=self.gz=self.txt=None
        self.done=False
        self._wipe()

    def _wipe(self):
        self.t=self.frame=self.phase=self.start=None
        self.players={}
        self.balls={}
        self.scores={}
        self.seen_touch={}
        self.pad_active=[]
        self.roster={}
        self.flight={}
        self.v_history={}
        self.total=Counter()
        self.boost={}
        self.last_text=float("-inf")
        self.last_sample=float("-inf")
        self.first_live=None
        self.trace=[]
        self.last_flush=monotonic()
        self.last_discontinuity=float("-inf")
        self.rebound={}
        self.segment=0
        self.max_frame_gap=0
        self.cadence=deque(maxlen=40)
        self.cadence_max=1

    def set_match_config(self,config):
        """Do not archive run commands, environment variables, or account IDs."""
        found={}
        duplicate=set()
        for c in config.player_configurations:
            pid=int(c.player_id)
            if not pid:
                continue
            kind=type(c.variety).__name__
            if pid in found:
                duplicate.add(pid)
            found[pid]={"team":int(c.team),"type":kind}
        self.configured={k:v for k,v in found.items() if k not in duplicate}
        if self.gz:
            self.record("match_config", provenance="DIRECTO", players=self.configured)

    def _identity(self,p):
        kind=self.configured.get(p.player_id,{})
        var=kind.get("type") if kind.get("team")==p.team else None
        if var in {"CustomBot","PsyonixBot","Human"}:
            typ={"CustomBot":"bot RLBot","PsyonixBot":"bot de fábrica","Human":"humano"}[var]
            return typ,"MatchConfiguration.player_id+team"
        if p.is_bot:
            return "bot (tipo no corroborado)","GamePacket.is_bot=true"
        return "tipo sin corroborar","GamePacket.is_bot=false (también observado en bots de fábrica)"

    def set_field(self,field):
        self.field=field
        self.goals=[(g.team_num,xyz(g.location),xyz(g.direction),g.width,g.height) for g in field.goals]
        self.pads=[(xyz(p.location),p.is_full_boost) for p in field.boost_pads]
        self.field_key=encoded(field)
        if self.gz:
            self._field()

    def _field(self):
        if self.field_key:
            self.record("field", provenance="DIRECTO", flatbuffer_b64=self.field_key,
                        goals=self.goals,pads=self.pads)

    def _open(self,t):
        self.directory.mkdir(parents=True,exist_ok=True)
        stem=datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")+"-"+uuid4().hex[:8]
        self.path=self.directory/(stem+".jsonl.gz")
        self.report_path=self.directory/(stem+".txt")
        self.raw=self.path.open("xb")
        try:
            self.gz=GzipFile(fileobj=self.raw,mode="wb",compresslevel=1)
            self.txt=self.report_path.open("x",encoding="utf-8",newline="\n")
        except BaseException:
            if self.gz: self.gz.close()
            self.raw.close()
            self.raw=self.gz=self.txt=None
            raise
        self.start=t
        self.record("header",schema=SCHEMA,source=SOURCE,created=datetime.now().astimezone().isoformat(),
                    metadata=self.meta,time_axis="MatchInfo.seconds_elapsed",position_units="uu",
                    rotation_order="pitch,yaw,roll radians", game_packet="base64(GamePacket.pack())")
        self._field()
        if self.configured: self.record("match_config", provenance="DIRECTO", players=self.configured)
        self.txt.write("ARENA LOCAL / REVISIÓN DE PARTIDA\n")
        self.txt.write(f"Fuente: {SOURCE}. Registro local, sin vídeo.\n")
        if self.meta: self.txt.write(label(self.meta)+"\n")
        self.txt.write(
            "DIRECTO = enviado por el juego. CALCULADO = derivado de muestras. "
            "NO CONFIRMADO = señales compatibles, no observación de la causa.\n"
            "t = reloj transcurrido del paquete, incluye pausas/repeticiones; reloj HUD se registra aparte. "
            "XYZ/velocidad en unidades Unreal; rotación pitch,yaw,roll en radianes.\n"
            "Identidad # = player_id de RLBot dentro de la partida, no ID de cuenta. "
            "Orientación y trayectoria no implican intención. No hay latencia del mando ni rango oficial.\n"
            "El .jsonl.gz conserva cada paquete recibido sin interpolar. El TXT resume posiciones cada segundo "
            "y documenta cambios con fotograma. Secuencia puede omitir eventos que el juego no envió.\n"
            "RLBot no envía un evento físico de cuatro ruedas en el balón ni una etiqueta Musty. "
            "Se separa recuperar disponibilidad, usarla y atribuirla al balón. "
            "No se atribuyen demos, bumps o recogidas sin evidencia suficiente.\n\n")
        self.flush()

    def record(self,kind,**data):
        self.trace.append(dumps({"k":kind,**data},ensure_ascii=False,separators=(",",":"),default=str).encode("utf-8")+b"\n")

    def event(self,source,key,text,**details):
        self.total[key]+=1
        self.record("event",source=source,key=key,t=self.t,frame=self.frame,**details)
        self.txt.write(f"[t={self.t:8.3f} f={self.frame:>8} G{self.segment}] [{source}] {text}\n")

    def flush(self):
        if not self.gz:
            return
        if self.trace:
            self.gz.write(b"".join(self.trace))
            self.trace.clear()
        self.gz.flush()
        self.raw.flush()
        self.txt.flush()
        self.last_flush=monotonic()

    def _finish(self,reason):
        if not self.gz:
            return
        try:
            self.record("end",reason=reason,completed=(reason=="Ended"),t=self.t,
                        scores=self.scores,counters=dict(self.total),boost_net_observed=self.boost,
                        max_frame_gap=self.max_frame_gap)
            self.txt.write("\nFIN: "+reason+"; marcador RLBot "+str(self.scores)+
                           f"; paquetes únicos: {self.total['packets']}; mayor salto de frame: {self.max_frame_gap}.\n")
            self.txt.write("Cambios netos observados de boost en juego activo (no gasto/recogida exactos):\n")
            for pid,(gain,loss) in sorted(self.boost.items()):
                self.txt.write(f"  #{pid} {self.roster.get(pid,('?',))[0]}: +{gain:.1f} / -{loss:.1f}\n")
            self.txt.write("Conteos de eventos de este informe: "+label(dict(self.total))+"\n")
            self.flush()
        finally:
            for f in (self.gz,self.raw,self.txt):
                try: f.close()
                except OSError: pass
            self.raw=self.gz=self.txt=None

    def close(self,reason="desconectado"):
        self._finish(reason)
        self.done=True

    def _reset_geometry_enabled(self):
        # Only apply the conservative central-volume exclusion on known soccar profiles.
        m=str(self.meta.get("mode",self.meta.get("modo",""))).casefold()
        return ("split" in m or m in {"soccar","fútbol","futbol","soccer"}) and len(self.goals)==2 and max(abs(g[1][1]) for g in self.goals)>4700 and not str(self.meta.get("map","")).casefold().startswith(("labs_", "throwback"))

    def _strict_reset(self,p,old,state,touch,ball_objects,seq):
        if touch is None or not self._reset_geometry_enabled():
            return
        b=ball_objects.get(touch.ball_index)
        if b is None or type(b.shape).__name__!="SphereShape":
            return
        x,y,z=xyz(p.physics.location)
        bx,by,bz=xyz(b.physics.location)
        if max(abs(x),abs(bx))>3300 or max(abs(y),abs(by))>4250 or min(z,bz)<260 or max(z,bz)>1680:
            return
        geom=underside(p,touch)
        if geom is None:
            return
        radius=b.shape.diameter*.5
        radial=dist(xyz(touch.location),xyz(b.physics.location))
        if not radius*.70<=radial<=radius*1.35:
            return
        touch_key=(touch.game_seconds,touch.ball_index)
        if seq.get("used_touch")==touch_key:
            return
        seq["used_touch"]=touch_key
        seq["count"]+=1
        seq["candidate"]=(self.t,seq["count"],touch.game_seconds)
        self.event("NO CONFIRMADO","reset_ball",f"#{p.player_id}: reset de balón compatible #{seq['count']} de este vuelo. "
                   "Recuperación observada + toque propio sincronizado + contacto del lado de las ruedas, lejos de superficies; "
                   "la API no expone ruedas individuales.",id=p.player_id,flight_reset=seq["count"],touch_time=touch.game_seconds,
                   ball=touch.ball_index,geometry=geom,touch_radius=round(radial,2),cadence_max=self.cadence_max)

    def feed(self,packet):
        mi=packet.match_info
        t,frame,phase=float(mi.seconds_elapsed),int(mi.frame_num),int(mi.match_phase)
        if not isfinite(t):
            return
        if self.done:
            if phase not in {1,2,3}: return
            self._wipe()
            self.done=False
        if not self.gz:
            if phase not in {1,2,3}: return
            self._open(t)
        if self.t is not None and t+0.25 < self.t:
            self._finish("reinicio_sin_Ended")
            self._wipe()
            if phase not in {1,2,3}: return
            self._open(t)
        phase_prev=self.phase
        step=frame-self.frame if self.frame is not None else 0
        dt=t-self.t if self.t is not None else 0.0
        if step==0 and dt==0 and phase==phase_prev:
            self.record("packet",t=t,frame=frame,duplicate=True,flatbuffer_b64=encoded(packet))
            self.total["duplicate_packets"]+=1
            self._maybe_flush()
            return
        live_pair=phase in LIVE and phase_prev in LIVE
        if live_pair and 1<=step<=6 and 0<dt<=.06:
            self.cadence.append(step)
            if len(self.cadence)>=12 and self.total["packets"]%12==0:
                # RLBot may publish at e.g. 60 Hz over 120 Hz simulation.
                # Accommodate the observed regular cadence, never bridge long holes.
                ordered=sorted(self.cadence)
                nominal=ordered[len(ordered)//2]
                self.cadence_max=min(4,nominal+1) if nominal>=2 else 1
        contiguous=live_pair and 1<=step<=self.cadence_max and 0<dt<=.034
        sample_continuous=(1<=step<=6 and 0<dt<=.075 and phase in LIVE and phase_prev in LIVE)
        self.frame,self.t,self.phase=frame,t,phase
        self.total["packets"]+=1
        self.record("packet",t=t,frame=frame,flatbuffer_b64=encoded(packet))
        if step>1:
            self.total["frame_jumps"]+=1
            self.max_frame_gap=max(self.max_frame_gap,step)
        if not contiguous:
            self.flight.clear()
        if not sample_continuous:
            self.v_history.clear()
            self.rebound.clear()
            self.last_discontinuity=t
        teams={x.team_index:x.score for x in packet.teams}
        if phase!=phase_prev:
            if phase==2: self.segment+=1
            self.event("DIRECTO","phase",f"Fase: {PHASES[phase] if 0<=phase<len(PHASES) else phase}; reloj HUD {mi.game_time_remaining:.2f}s"
                       + (" (prórroga)" if mi.is_overtime else ""),phase=phase,hud=mi.game_time_remaining,overtime=mi.is_overtime)
        if teams!=self.scores:
            prior=self.scores
            self.event("DIRECTO","score",f"{'Marcador' if not prior else 'Cambio de marcador'} azul {teams.get(0,'?')} : {teams.get(1,'?')} naranja.",
                       previous=prior,teams=teams)
            self.scores=teams
        current={}
        balls=dict(enumerate(packet.balls))
        ball_states={i:kinematics(b.physics,self.balls.get(i) if sample_continuous else None,dt) for i,b in balls.items()}
        fresh={}
        for p in packet.players:
            pid=p.player_id
            if pid in current:
                self.event("DIRECTO","identity_collision",f"ID duplicado #{pid}; análisis por identidad suspendido para este paquete.",id=pid)
                self.players.clear()
                self.flight.clear()
                self._maybe_flush()
                return
            typ, typ_source=self._identity(p)
            identity=(label(p.name),p.team,typ)
            previous=self.players.get(pid) if self.roster.get(pid)==identity else None
            if self.roster.get(pid)!=identity or pid not in self.players:
                self.roster[pid]=identity
                self.flight.pop(pid,None)
                self.seen_touch.pop(pid,None)
                self.event("DIRECTO","roster",f"#{pid}: {identity[0]} / equipo {p.team} / {typ} [{typ_source}]",
                           id=pid,name=identity[0],team=p.team,is_bot_flag=p.is_bot,participant_type=typ,type_source=typ_source)
            pos=xyz(p.physics.location)
            v=xyz(p.physics.velocity)
            ar=int(p.air_state)
            jump=(bool(p.has_jumped),bool(p.has_double_jumped),bool(p.has_dodged))
            dead=p.demolished_timeout>=0
            stats=tuple(getattr(p.score_info,name) for name in STATS)
            state=(pos,v,ar,jump,dead,float(p.boost),stats,float(p.dodge_timeout),bool(p.last_input.boost))
            current[pid]=state
            touch=p.latest_touch
            if touch is not None:
                touch_key=(touch.game_seconds,touch.ball_index)
                if touch_key!=self.seen_touch.get(pid):
                    self.seen_touch[pid]=touch_key
                    if phase in {2,3,4} and (previous is not None or 0<=t-touch.game_seconds<=.04):
                        if abs(t-touch.game_seconds)<=.15 and touch.ball_index in balls:
                            fresh.setdefault(touch.ball_index,[]).append((p,touch))
                        self.event("DIRECTO","touch",f"Toque #{pid} balón {touch.ball_index} t_toque={touch.game_seconds:.3f}; "
                                   f"contacto {fmt(xyz(touch.location))}, normal {fmt(xyz(touch.normal))}.",
                                   id=pid,touch_time=touch.game_seconds,ball=touch.ball_index,
                                   location=xyz(touch.location),normal=xyz(touch.normal))
            if previous is not None:
                for j in range(1,len(stats)):
                    n=stats[j]-previous[6][j]
                    if n>0:
                        self.event("DIRECTO","stat_"+STATS[j],f"#{pid} {identity[0]}: +{n} {STAT_ES[j]} (contador del juego).",
                                   id=pid,increment=n,total=stats[j])
                if dead!=previous[4]:
                    self.event("DIRECTO","demolished" if dead else "respawn",
                               f"#{pid}: "+("demolido, autor no especificado." if dead else "ya no figura demolido."),
                               id=pid,timeout=p.demolished_timeout)
                if sample_continuous and not (previous[4] or dead):
                    change=state[5]-previous[5]
                    if abs(change)>1e-5:
                        gain,loss=self.boost.setdefault(pid,[0.,0.])
                        self.boost[pid]=[gain+max(change,0),loss+max(-change,0)]
                    if state[8]!=previous[8]:
                        self.event("DIRECTO","boost_button",f"#{pid}: botón de boost {'activo' if state[8] else 'inactivo'}, reserva {state[5]:.1f}.",
                                   id=pid,input=state[8],reserve=state[5])
                    if ar!=previous[2]:
                        if ar in {1,2,3}:
                            self.event("DIRECTO",("","jump","double_jump","dodge")[ar],
                                       f"#{pid}: {AIR[ar]} reportado en {fmt(pos)}.",id=pid,pos=pos,
                                       dodge_dir=[p.dodge_dir.x,p.dodge_dir.y] if ar==3 else None)
                        elif ar==0:
                            self.event("DIRECTO","surface",f"#{pid}: volvió a tener contacto con una superficie en {fmt(pos)} (suelo/pared no especificado).",id=pid,pos=pos)
                if contiguous and not (dead or previous[4]):
                    self._flight(p,previous,state,balls)
                if dead or ar==0:
                    self.flight.pop(pid,None)
        self._touch_effects(fresh,ball_states,sample_continuous)
        if sample_continuous:
            self._pads(packet.boost_pads,current)
            self._rebounds(balls,ball_states,fresh)
        self.pad_active=[p.is_active for p in packet.boost_pads]
        for pid in self.players.keys()-current.keys():
            self.event("DIRECTO","missing_player",f"#{pid} ya no figura en el paquete.",id=pid)
            self.flight.pop(pid,None)
        if t-self.last_sample>=.099 or phase!=phase_prev:
            self._sample(packet,current,ball_states,mi,sample_continuous,dt)
        for i,(s,a) in ball_states.items():
            self.v_history.setdefault(i,deque(maxlen=8)).append((t,s["v"]))
        self.players=current
        self.balls={i:s["v"] for i,(s,_) in ball_states.items()}
        self._maybe_flush()
        if phase==7:
            self.close("Ended")

    def _maybe_flush(self):
        if len(self.trace)>=160 or monotonic()-self.last_flush>=.75:
            self.flush()

    def _flight(self,p,old,cur,balls):
        pid=p.player_id
        a,flags=cur[2],cur[3]
        if old[2]==0 and a!=0:
            self.flight[pid]={"count":0,"candidate":None,"transition":None,"dodged":None,"musty":False}
        seq=self.flight.get(pid)
        if seq is None or a==0:
            return
        if (any(old[3]) and not any(flags) and old[2]!=0 and a==4
                and old[2] in {1,2,3,4}):
            seq["transition"]=self.t
            seq["candidate"]=None
            self.event("DIRECTO","dodge_rearmed",f"#{pid}: volvió el estado de dodge libre durante el mismo vuelo continuo; causa no observada.",
                       id=pid,previous_flags=old[3],flags=flags)
        touch=p.latest_touch
        rearm=seq["transition"]
        if rearm is not None and self.t-rearm<=.034 and a==4 and not any(flags):
            if touch is not None and abs(touch.game_seconds-rearm)<=.034 and abs(self.t-touch.game_seconds)<=.034:
                self._strict_reset(p,old,cur,touch,balls,seq)
                seq["transition"]=None
        if flags[2] and not old[3][2]:
            r=rot(p.physics.rotation)
            seq["dodged"]=(self.t,r,(p.dodge_dir.x,p.dodge_dir.y),p.last_input.pitch)
            seq["musty"]=False
        if (flags[2] and not old[3][2]) or (flags[1] and not old[3][1]):
            if seq["candidate"]:
                when,num,at=seq.pop("candidate")
                seq["candidate"]=None
                self.event("DIRECTO","reset_use",f"#{pid}: {'dodge' if flags[2] else 'doble salto'} posterior al candidato #{num} "
                           f"en el mismo vuelo (+{self.t-when:.3f}s); el origen del reset sigue no confirmado.",
                           id=pid,prior_candidate=num,prior_touch=at,seconds_after=self.t-when)
        # Negative pitch command, longitudinal dodge, visible rotation and the player's own new touch.
        # These clues are preserved for review, not used as proof of a Musty.
        d=seq["dodged"]
        if (d and not seq["musty"] and touch is not None and 0<self.t-d[0]<=.27
                and d[0]<touch.game_seconds<=self.t+.015 and self.t-touch.game_seconds<=.025
                and d[3]<-.65 and abs(d[2][0])>=.8 and abs(d[2][1])<=.25):
            new=rot(p.physics.rotation)
            if abs(angle(new[0],d[1][0]))>=.55 and abs(angle(new[1],d[1][1]))<=.60:
                seq["musty"]=True
                self.event("NO CONFIRMADO","aerial_dodge_touch",f"#{pid}: toque con dodge aéreo longitudinal y rotación de pitch. "
                           "Señal para revisar un posible Musty; no se cuenta como Musty.",
                           id=pid,dodge_at=d[0],touch_at=touch.game_seconds,dodge_dir=d[2],
                           pitch_input=d[3],rot_before=d[1],rot_after=new)
    
    def _touch_effects(self,fresh,ball_states,continuous):
        if not continuous:
            return
        for i,hits in fresh.items():
            if len(hits)!=1 or i not in ball_states:
                continue
            p,touch=hits[0]
            before=next((v for at,v in reversed(self.v_history.get(i,()))
                         if 0<touch.game_seconds-at<=.05),None)
            if before is None or not -.002<=self.t-touch.game_seconds<=.045:
                continue
            after=ball_states[i][0]["v"]
            self.event("CALCULADO","touch_velocity",f"Balón {i} tras toque #{p.player_id}: v antes {fmt(before)} -> v observada {fmt(after)} (no atribución exclusiva).",
                       id=p.player_id,ball=i,v_before=before,v_after=after,delta=sub(after,before),touch_time=touch.game_seconds)

    def _pads(self,pads,current):
        for i,(pad,previous) in enumerate(zip(pads,self.pad_active)):
            if previous and not pad.is_active:
                location=self.pads[i][0] if i<len(self.pads) else None
                owners=[]
                if location is not None:
                    for pid,state in current.items():
                        old=self.players.get(pid)
                        if old and not (old[4] or state[4]) and dist(state[0],location)<=195:
                            owners.append((pid,round(state[5]-old[5],2)))
                self.event("DIRECTO","pad_off",f"Pad {i} pasó a inactivo"+(f" en {fmt(location)}." if location else "."),
                           pad=i,location=location)
                if len(owners)==1 and owners[0][1]>.1:
                    self.event("NO CONFIRMADO","pad_candidate",f"Pad {i}: #{owners[0][0]} único coche cercano con aumento neto +{owners[0][1]:.1f}.",
                               pad=i,player=owners[0][0],net=owners[0][1])

    def _rebounds(self,balls,states,fresh):
        for i,b in balls.items():
            prev=self.balls.get(i)
            if prev is None or i in fresh or type(b.shape).__name__!="SphereShape":
                continue
            # The game does not expose general contact data. Describe a near-floor reversal only.
            s,_=states[i]
            h=b.shape.diameter*.5
            if (h>0 and h-15<=s["p"][2]<=h+40 and prev[2]<-90 and s["v"][2]>85
                    and self.t-self.rebound.get(i,-99)>.2):
                self.rebound[i]=self.t
                self.event("NO CONFIRMADO","possible_bounce",f"Balón {i}: inversión vertical cerca del piso; compatible con rebote, no colisión confirmada.",
                           ball=i,z=s["p"][2],prior_vz=prev[2],vz=s["v"][2])

    def _sample(self,packet,current,balls,mi,continuous,dt):
        self.last_sample=self.t
        pp={}
        for p in packet.players:
            pid=p.player_id
            s=current[pid]
            old=self.players.get(pid)
            d,a=kinematics(p.physics,old[1] if continuous and old and not (s[4] or old[4]) else None,dt)
            pp[pid]={"direct":dict(d,boost=s[5],air=s[2],flags=s[3],timeout=s[7],demo=s[4],
                                  stats=dict(zip(STATS,s[6])),input={k:getattr(p.last_input,k) for k in CONTROLS}),
                     "calc":{"acc":a,"ball_dist":{i:round(dist(s[0],v["p"]),1) for i,(v,_) in balls.items()},
                             "goal_dist":[[g[0],round(dist(s[0],g[1]),1)] for g in self.goals]}}
        pairs=[[i,j,round(dist(current[i][0],current[j][0]),1)] for i,j in combinations(current,2)]
        self.record("sample",t=self.t,frame=self.frame,hud=mi.game_time_remaining,score=self.scores,
                    players=pp,balls={i:{"direct":s,"calc":{"acc":a,"goal_dist":[[g[0],round(dist(s["p"],g[1]),1)] for g in self.goals]}}
                                     for i,(s,a) in balls.items()},player_dist=pairs)
        if self.phase not in LIVE or self.t-self.last_text<.98:
            return
        self.last_text=self.t
        self.txt.write(f"[t={self.t:8.3f} f={self.frame:>8} G{self.segment}] MUESTRA | HUD {mi.game_time_remaining:.2f}s | {self.scores}\n")
        for i,(s,a) in balls.items():
            self.txt.write(f"  Balón {i}: p={fmt(s['p'])} v={fmt(s['v'])}"+
                           (" a="+fmt(a)+" [calculado]" if a else "")+"\n")
        for pid,row in pp.items():
            s,c=row["direct"],row["calc"]
            self.txt.write(f"  #{pid} {self.roster[pid][0]}: p={fmt(s['p'])} v={fmt(s['v'])} "
                           f"rot={fmt(s['rot'])} boost={s['boost']:.1f} "
                           f"{'demolido' if s['demo'] else AIR[s['air']] if 0<=s['air']<len(AIR) else s['air']} "
                           f"| d_balón={c['ball_dist']} d_portería={c['goal_dist']} [calculado]\n")
        if pairs:
            self.txt.write("  Distancias entre coches [calculado]: "+", ".join(f"#{i}–#{j}: {d:.0f}" for i,j,d in pairs)+"\n")
