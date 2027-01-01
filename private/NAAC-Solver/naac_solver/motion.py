# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Coupled, bounded proposals for articulated MMD limbs in world millimetres."""
import ctypes as ct
import numpy as np
from .native import kernels

from .kinematics import norm, unit, turn, mul, bound
from .anatomy import distance, CHAINS, finger_envelope
from .guidance import palm


def _support(x, lengths, pairs, radius, memory, guidance=None):
    if not len(pairs):
        return np.empty((len(x),0,10))
    lib = kernels()
    call = lib.cc_support
    call.argtypes = [ct.c_int]*5 + [ct.c_double]*2 + [ct.c_void_p]*6
    call.restype = ct.c_int
    bounds = np.r_[0, np.cumsum(lengths)].astype(np.int32)
    pairs = np.ascontiguousarray(pairs, np.int32).reshape(-1,2)
    assert x.ndim == 3 and x.shape[2] == 3
    x = np.ascontiguousarray(x, np.float64)
    out = np.empty((len(x), len(pairs), 10), np.float64)
    count,indices,tracks=0,None,None
    if guidance is not None:
        mapping,values=guidance
        if mapping.shape!=(len(pairs),) or values.shape!=(len(values),len(x),3):
            raise ValueError('预热方向与运动分区或帧数不符')
        count,indices,tracks=len(values),mapping.ctypes.data,values.ctypes.data
    code = call(len(x),x.shape[1],len(lengths),len(pairs),count,radius,memory,
                x.ctypes.data,bounds.ctypes.data,pairs.ctypes.data,indices,tracks,out.ctypes.data)
    if code:
        raise ValueError(f"运动分区几何数据不正确 ({code})")
    return out


def _temporal(h, b, speed=5., accel=22.,free=None):
    """Banded normal equations with L2 costs on changes in velocity/acceleration."""

    n, p = b.shape
    buff = np.zeros((min(n*p, 2*p+1),n*p))
    iu,ju = np.tril_indices(p)
    buff[iu-ju,np.arange(n)[:,None]*p+ju] = h[:,iu,ju]
    for row, u, weight in [(1,[-1,1],speed),(2,[1,-2,1],accel)]:
        if n<=row:continue
        for j, v in enumerate(u):
            for k in range(j+1):
                buff[(j-k)*p,k*p:(n-row+k)*p] += weight*v*u[k]
    if free is not None:
        # Fixed channel rows have zero RHS and zero spatial Jacobian.
        # Remove only the temporal couplings to them, retaining the diagonal
        # cost at each adjacent free frame so the edit fades into the source.
        for gap in (1,2):
            if n>gap:
                buff[gap*p,:(n-gap)*p]*=(free[:-gap]&free[gap:]).ravel()
    buff[0,:p] += 1.e7
    result=np.array(b,dtype='f8',order='C',copy=True)
    band=np.ascontiguousarray(buff.T)
    lib = kernels()
    solve=lib.cc_band
    solve.argtypes=[ct.c_int,ct.c_int,ct.c_void_p,ct.c_void_p]
    solve.restype=ct.c_int
    err=solve(n*p,band.shape[1],band.ctypes.data,result.ctypes.data)
    if err:
        raise RuntimeError(f'动作平滑矩阵不可解 ({err})')
    result[0,:] = 0.
    return result


def _fit(jac, frame, rhs, reg, prev, weights, speed=5., accel=22., trust=.45,
         *,bias=None,progress=None,free=None):
    """Active-set least squares; upper bounds are applied in pose space."""
    n,p = prev.shape
    scale = norm(jac)*.016+1.15
    linear = jac/scale[:,None]
    threshold = rhs/scale
    linear *= weights[:,None]
    threshold *= weights
    x = prev.copy()
    H = reg+np.eye(p)*trust
    for step in range(7):
        if progress: progress(step,7)
        current = np.einsum('ij,ij->i',linear,x[frame])
        active = current < threshold
        a,b,f = linear[active],threshold[active],frame[active]
        e = H.copy()
        v = prev*trust
        if bias is not None: v+=bias
        if len(f):
            # Contacts arrive in frame order.
            blocks=np.r_[0,1+np.flatnonzero(np.diff(f))]
            e[f[blocks]] += np.add.reduceat(a[:,:,None]*a[:,None,:],blocks,axis=0)
            v[f[blocks]] += np.add.reduceat(a*b[:,None],blocks,axis=0)
        if free is not None: v[~free]=0.
        xn = _temporal(e,v,speed,accel,free)
        if np.max(abs(xn-x))<1.e-4:
            x=xn
            break
        # Restrict a Newton step so that crossing active sets does not oscillate.
        delta = xn-x
        a0 = current-threshold
        da = np.einsum('ij,ij->i',linear,delta[frame])
        cost = (delta*np.einsum('nij,nj->ni',e,delta)).sum()
        cost += speed*np.sum(np.diff(delta,axis=0)**2)+accel*np.sum(np.diff(delta,n=2,axis=0)**2)
        lo,hi=0.,1.
        for _ in range(8):
            t=(lo+hi)/2.
            g=(t-1)*cost+np.dot(da,np.minimum(0.,a0+t*da)-np.where(active,a0+t*da,0.))
            if g>0:hi=t
            else:lo=t
        x += delta*hi
    return x


def _skew(x):
    """Matrix mapping an angular velocity to the velocity of point x."""
    a,b,c = np.moveaxis(x,-1,0)
    m = np.zeros(x.shape+(3,))
    m[...,0,1],m[...,0,2],m[...,1,0] = c,-b,-c
    m[...,1,2],m[...,2,0],m[...,2,1] = a,b,-a
    return m


def matrix_vector(m):
    """SO(3) logarithm, including rotations close to 180 degrees."""
    a=np.asarray(m)
    v=np.stack((a[...,2,1]-a[...,1,2],a[...,0,2]-a[...,2,0],a[...,1,0]-a[...,0,1]),-1)
    cos=np.clip((np.trace(a,axis1=-2,axis2=-1)-1.)*.5,-1.,1.)
    angle=np.arctan2(.5*norm(v),cos)
    axis=unit(v)
    rare=cos<-.99999
    if np.any(rare):
        row=a[rare]+np.eye(3)
        major=row[np.arange(len(row)),norm(row).argmax(1)]
        sign=np.where(np.sum(major*v[rare],axis=1)<0.,-1.,1.)
        axis[rare]=unit(major)*sign[:,None]
    return axis*angle[...,None]


def _width(mask, padding):
    result=mask.copy()
    for i in range(1,min(padding+1,len(mask))):
        result[i:] |= mask[:-i]
        result[:-i] |= mask[i:]
    return result


def controls_for(key):
    if key.endswith('Arm'):
        return [key[0]+p for p in ('Shoulder','Arm','Fore','Hand')]
    return [key[0]+p for p in ('Thigh','Shin','Foot','IK')]


def can_move(role,part):
    if part=='Head' or part=='Torso': return False
    if role[0]!=part[0]: return False
    allowed={'Arm':('Shoulder','Arm'),'Fore':('Shoulder','Arm','Fore'),
             'Hand':('Shoulder','Arm','Fore','Hand'),'Thigh':('Thigh','IK'),
             'Shin':('Thigh','Shin','IK'),'Foot':('Thigh','Shin','Foot','IK')}
    return role[1:] in allowed.get(part[1:],())


def movers(e,controls):
    parts=e['a'],e['b']
    # Solve with the free arm first when a hand meets a load-bearing leg.
    active=[k for k in controls if any(can_move(k,p) for p in parts)]
    arms=[k for k in active if k[1:] in ('Shoulder','Arm','Fore','Hand')]
    return arms or active


class Parts:
    """Overlapping supports guide rotations. Never use these shapes to certify fit."""
    def __init__(self,d,refined=False):
        self.groups=[]
        self.labels=[]
        self.region=[]
        self.level=[]
        influence=d.weights[:,np.isin(d.roles,['LArm','RArm'])].sum(1)
        def add(name,ids,region,level=-1):
            if len(ids)<3: return
            self.groups.append(ids)
            self.labels.append(name)
            self.region.append(region)
            self.level.append(level)
        def split(key,start,end,bands,level=-1):
            if key not in d.vi: return
            ids=d.vi[key]
            if key=='Torso': ids=ids[influence[ids]<.04]
            if start not in d.tags or end not in d.tags:
                add(key,ids,key,level)
                return
            t=d.relative(start,end)[ids]
            for i,(a,b) in enumerate(bands):
                add(key+str(i),ids[(t>=a)&(t<b)],key,level)
        inf=np.inf
        if 'Head' in d.vi: add('Head',d.vi['Head'],'Head')
        split('Torso','Torso','Neck',[(-inf,.48),(.39,.81),(.73,inf)])
        if 'Hip' in d.vi: add('Hip',d.vi['Hip'],'Torso')
        for s in 'LR':
            split(s+'Thigh',s+'Thigh',s+'Shin',[(-inf,.35),(.26,.68),(.58,inf)],0)
            split(s+'Shin',s+'Shin',s+'Foot',[(-inf,.52),(.43,inf)],1)
            if s+'Foot' in d.vi: add(s+'Foot',d.vi[s+'Foot'],s+'Foot',2)
        for s in 'LR':
            split(s+'Arm',s+'Arm',s+'Fore',[(.22,.41),(.34,.69),(.60,inf)],0)
            split(s+'Fore',s+'Fore',s+'Hand',[(-inf,.56),(.46,inf)],1)
            hand=s+'Hand'
            if hand not in d.vi: continue
            v=d.vi[hand]
            digits=[i for k,i in d.tags.items() if k.startswith(s+'Digit')]
            if not digits:
                add(hand,v,hand,2)
                continue
            w=d.weights[:,digits].sum(1)
            add(s+'Palm',v[w[v]<.75],hand,2)
            covered=w[v]<.75
            for k in range(5):
                ids=[i for tag,i in d.tags.items() if tag.startswith(s+'Digit'+str(k))]
                if ids:
                    sel=d.weights[np.ix_(v,ids)].sum(1)>.03
                    if sel.sum()>=3:
                        add(s+'Finger'+str(k),v[sel],hand,2)
                        covered|=sel
            if int((~covered).sum())>=3: add(hand,v[~covered],hand,2)
        # Later passes must cover mixed shoulder/chest weights and fingers
        # buried between two regions. They are absent from the stiff inner
        # support bands. Add overlapping, measured root caps as obstacles for
        # distal joints. Do not turn a continuous shoulder seam into a gap.
        if refined:
            for s in 'LR':
                arm=s+'Arm'
                if arm not in d.tags or s+'Fore' not in d.tags: continue
                mix=d.weights[:,d.roles==arm].sum(1)
                proximal=d.relative(arm,s+'Fore')<.30
                mask=(mix>.005)&proximal
                ids=np.unique(np.r_[d.vi.get('Torso',np.array([],int)),d.vi.get(arm,np.array([],int))])
                add(s+'Cap',ids[mask[ids]],'Torso')
            for s in 'LR':
                hand=s+'Hand'
                if hand in d.vi: add(s+'Glove',d.vi[hand],hand,2)
        self.lengths=np.array(list(map(len,self.groups)))
        self.index=np.concatenate(self.groups)
        self.knots=np.r_[0,self.lengths.cumsum()]
        self.chains=[CHAINS.get(k,'') for k in self.region]
        self.nodes=sorted(set(self.chains)-{''})
        self.level=np.array(self.level)
        self.zone=np.array(self.region)
        self.points=np.repeat(np.arange(len(self.labels)),self.lengths)

    def pairs(self,active):
        pairs=[]
        for i,a in enumerate(self.region):
            for j in range(i):
                b=self.region[j]
                ci,cj=self.chains[i],self.chains[j]
                if ci not in active and cj not in active: continue
                if a==b: continue
                if self.labels[i].endswith('Cap') or self.labels[j].endswith('Cap'):
                    other=j if self.labels[i].endswith('Cap') else i
                    if not self.region[other].endswith(('Hand','Fore')): continue
                if self.labels[i].endswith('Glove') or self.labels[j].endswith('Glove'):
                    other=j if self.labels[i].endswith('Glove') else i
                    if not self.region[other].endswith(('Thigh','Shin','Foot')): continue

                if ci==cj and abs(self.level[i]-self.level[j])<2:
                    # Shared joint rings cannot be translated apart. Include
                    # remote portions of each bent segment, never the hinge.
                    upper,lower=(i,j) if self.level[i]<self.level[j] else (j,i)
                    if not self.labels[upper].endswith('0') or not self.labels[lower].endswith('1'):
                        continue
                if {a,b} in ({'Torso','LThigh'},{'Torso','RThigh'}):
                    k=i if a!='Torso' else j
                    if self.labels[k].endswith('0'): continue
                if a.endswith('Thigh') and b.endswith('Thigh') and (
                        self.labels[i].endswith('0') and self.labels[j].endswith('0')):
                    continue
                pairs.append((i,j))
        self.links=np.asarray(pairs,int).reshape(-1,2)
        self.pairkey=[tuple(sorted((self.region[i],self.region[j]))) for i,j in pairs]


MAX_FLEX=np.deg2rad(148.)

# Degrees per normalized parameter and maximum angular excursion from source.
# IK parameters instead use a world-space displacement in millimetres.
SCALES={'Shoulder':(4.,3.,4.),'Arm':(12.,13.,12.),'Fore':(12.,2.,3.),'Hand':(10.,10.,10.),
        'Thigh':(5.,5.,5.),'Shin':(6.,1.,1.),'Foot':(4.,4.,4.),'IK':(8.,8.,8.)}
LIMITS={'Shoulder':10.,'Arm':26.,'Fore':22.,'Hand':19.,
        'Thigh':10.,'Shin':12.,'Foot':8.,'IK':18.}


class MotionFit:
    """Each outer pass starts from the last *evaluated* skin and its poses."""
    def __init__(self,d,base,records,available,prior,step,*,protected,
                 fidelity,visual,screen,previous_risks,repair_range,reference=None):
        self.d,self.base,self.step=d,base,step
        first,last=repair_range
        if not 1<=first<=last<d.n:
            raise ValueError('修正区间与采样帧数不匹配')
        self.editable=np.zeros(d.n,bool)
        self.editable[first:last+1]=True
        for role,values in prior.items():
            if (values.shape!=(d.n,3) or not np.isfinite(values).all()
                    or np.any(values[~self.editable])):
                raise ValueError(f'{role} 上一轮修正量无效或超出修正范围')
        self.fidelity,self.visual=fidelity,visual
        self.screen=screen
        self.g=g=Parts(d,refined=step>=3)
        self.records=records
        self.baseline_guards=getattr(d,'baseline_guards',{})
        self.fine=finger_envelope(protected,d.fps)
        enabled={k for k in available if k in d.tags}
        required=set()
        self.eligible={k:np.zeros(d.n,bool) for k in g.nodes}
        settled={k:np.zeros(d.n,bool) for k in g.nodes}
        self.requested=[]
        self.deferred=[]
        self.weights={}
        for t,contacts in enumerate(records):
            if not self.editable[t]: continue
            for pair in previous_risks[t]:
                e=contacts.get(pair)
                if e and e['grade'] in ('crossing','danger'): continue
                a,b=(CHAINS.get(k) for k in pair)
                if a==b: continue
                for chain in (a,b):
                    if chain in settled: settled[chain][t]=True
            for pair,e in contacts.items():
                if e['priority']<=0: continue
                keys=movers(e,enabled)
                if not keys: continue
                a,b=(CHAINS.get(k) for k in pair)
                # A single endpoint cannot independently translate the two
                # segments of its own hinge. Prefer an inter-chain separation
                # already achieved at this frame to re-bending that hinge.
                if (a in settled and a==b and e['distance']==1 and settled[a][t] and
                        len(keys)==1 and keys[0].endswith('IK')):
                    self.deferred.append((t,*pair))
                    continue
                self.requested.append((t,*pair))
                for chain in g.nodes:
                    if any(k in controls_for(chain) for k in keys):
                        required.add(chain)
                        self.eligible[chain][t]=True
                if pair not in self.weights:
                    self.weights[pair]=np.zeros(d.n)
                self.weights[pair][t]=e['priority']
        self.needed={chain:mask.copy() for chain,mask in self.eligible.items()}
        for k,mask in self.eligible.items():
            self.eligible[k]=_width(mask,3)&self.editable
        self.active=sorted(required)
        self.keys=[key for chain in self.active for key in controls_for(chain) if key in enabled]
        self.width=len(self.keys)*3
        self.intent={}
        self.guidance=None
        if not self.width: return
        g.pairs(self.active)
        if reference is not None:
            self.intent=reference.contacts(records,self.weights)
            self.guidance=reference.supports(g,self.intent)
        self.prior=prior
        self.slices={k:slice(j*3,j*3+3) for j,k in enumerate(self.keys)}
        self.units={}
        self.pivots={}
        self.hinges={}
        self.scale={}
        self.limit={}
        self.reach={}
        self.chain={}
        self.strength={}
        self.motion_mask={}
        for k in self.keys:
            role=k[1:]
            s=k[0]
            chain=next(c for c in self.active if k in controls_for(c))
            self.chain[k]=chain
            is_ik=role=='IK'
            scale=np.array(SCALES[role]) if is_ik else np.radians(SCALES[role])
            if role in ('Fore','Shin'):
                rv=matrix_vector(base.basis[:,base.tags[k],:3,:3])
                axis=np.argmax(np.mean(abs(rv),axis=0))
                sign=1. if rv[:,axis].mean()>=0 else -1.
                scale[[0,axis]]=scale[[axis,0]]
                self.hinges[k]=(rv,axis,sign)
            self.scale[k]=scale
            self.limit[k]=LIMITS[role] if is_ik else np.deg2rad(LIMITS[role])
            if role=='Hand':
                # Keep the fine gesture intact. Close finger contacts call
                # for proximal arm motion and at most 5 degrees at the wrist.
                self.limit[k]=np.deg2rad(LIMITS[role]-(LIMITS[role]-5.)*self.fine)
            self.pivots[k]=d.pivot(k)
            self.units[k]=(np.broadcast_to(np.eye(3),(d.n,3,3)) if is_ik else d.orientation(k))*scale
            self.reach[k]=np.array([can_move(k,p) for p in g.region])
            self.motion_mask[k]=_width(self.eligible[chain],12 if step==1 else 7)
            self.motion_mask[k]&=~(settled[chain]&~self.needed[chain])
            self.motion_mask[k]&=self.editable
            self.strength[k]=self.reach[k].astype(float)
            if is_ik:
                self.strength[k]*=np.select([g.level==0,g.level==1],[.28,.75],1.)
        self.target=3.45
        self._landmarks()
        self.detours=self._detours() if step>1 else []

    def _detours(self):
        """When two distal regions swap sides, pick a single bypass for the run.

        Independent nearest axes can reverse in one frame if the centres cross.
        Search in the plane normal to relative travel and prefer the route
        requiring the least combined displacement of the two actual skins.
        """
        from .priority import runs
        g=self.g
        routes=[]
        for pair,pressure in self.weights.items():
            a,b=pair
            if a[1:] not in ('Hand','Foot') or b[1:]!=a[1:] or a[0]==b[0]:
                continue
            ia,ib=[np.flatnonzero(g.zone==k) for k in pair]
            if not len(ia) or not len(ib): continue
            qa,qb=[np.flatnonzero(np.isin(g.points,ids)) for ids in (ia,ib)]
            for lo,hi in runs(np.flatnonzero(_width(pressure>0,1)).tolist()):
                if pressure[lo:hi+1].max()<5.: continue
                if hi-lo<2: continue
                lo,hi=max(1,lo-1),min(self.d.n-1,hi+1)
                tt=np.arange(lo,hi+1)
                left,right=[self.d.x[lo:hi+1,self.d.vi[key]] for key in pair]
                center=left.mean(1)-right.mean(1)
                close=int(norm(center).argmin())
                if close==0 or close==len(tt)-1: continue
                if unit(center[0])@unit(center[-1])>-.1: continue
                rad=min(np.mean(norm(v[close]-v[close].mean(0))) for v in (left,right))
                if norm(center[close])>rad*1.15: continue
                start,end=max(0,close-2),min(len(tt)-1,close+2)
                forward=unit(center[end]-center[start])
                if norm(forward)<.99: continue
                x=unit(np.cross(np.eye(3)[np.argmin(abs(forward))],forward))
                y=np.cross(forward,x)
                angle=np.arange(32)*np.pi/16
                axes=np.cos(angle)[:,None]*x+np.sin(angle)[:,None]*y
                tangent=center@forward
                # Curve the route back toward the original travel direction at
                # either end, so the hands can separate and keep moving.
                normal=unit(axes[None,:,:]*rad+forward*tangent[:,None,None])
                v1=np.einsum('tij,tkj->tki',left,normal).min(2)
                v2=np.einsum('tij,tkj->tki',right,normal).max(2)
                score=np.maximum(0.,self.target-v1+v2)
                # Screen-space cost of a candidate bypass follows each frame's
                # optical axis. Preserve the physical distance term for depth.
                score2=score**2
                if self.visual and a in self.d.tags and b in self.d.tags:
                    mid=(self.d.pivot(a)+self.d.pivot(b))*.5
                    _,view,_=self.screen.project(mid)
                    projected=np.einsum('tij,tkj->tki',view[tt],normal)*self.screen.factor
                    score2*=1.+self.visual*np.minimum(1.,norm(projected)**2)
                if pair in self.intent:
                    # A crossing gesture may exchange sides as it progresses.
                    # Compare each bypass to the time-varying frozen relation.
                    hint=self.intent[pair][tt]
                    alignment=np.einsum('tij,tj->ti',normal,hint)
                    score2+=rad**2*(norm(hint)[:,None]-alignment)
                best=np.argmin(score2.sum(0)+score2.max(0))
                route=normal[:,best]
                steps=np.where(score[:,best]>.1)[0]
                if len(steps):
                    routes.append((pair,tt[steps],route[steps],qa,qb))
        return routes

    def _steer(self,p,r):
        g=self.g
        for pair,tt,directions,qa,qb in self.detours:
            links=np.array([i for i,k in enumerate(g.pairkey) if k==pair],int)
            if not len(links): continue
            # One separating plane for the whole regions. Use the two actual
            # support points to distribute the correction between both chains.
            for t,axis in zip(tt,directions):
                left,right=p[t,qa],p[t,qb]
                a=qa[np.argmin(left@axis)]
                b=qb[np.argmax(right@axis)]
                i,j=g.points[a],g.points[b]
                link=next(z for z in links if set(g.links[z])=={i,j})
                r[t,links,0]=-1.e30
                gap=(p[t,a]-p[t,b])@axis
                if g.links[link,0]!=i: a,b,axis=b,a,-axis
                r[t,link]=np.r_[gap,axis,p[t,a],p[t,b]]

    def geometry(self,x):
        g,d=self.g,self.d
        # Gather in frame-major order directly. Advanced indexing would first
        # materialise a vertex-major copy as large as the whole motion.
        v=np.take(np.asarray(d.x),g.index,axis=1)
        piv,units={},{}
        self.prediction={name:cur for name,(part,cur,ref,size) in self.landmarks.items()}
        for chain in self.active:
            frame=np.broadcast_to(np.eye(3),(d.n,3,3)).copy()
            delta=np.zeros((d.n,3))
            stages={}
            for k in controls_for(chain):
                if k not in self.slices: continue
                sl=self.slices[k]
                p=self.pivots[k]
                piv[k]=mul(frame,p)+delta
                units[k]=frame@self.units[k]
                if k.endswith('IK'):
                    shift=mul(units[k],x[:,sl])
                    for name,(part,cur,ref,size) in self.landmarks.items():
                        if can_move(k,part):
                            self.prediction[name]=self.prediction[name]+shift*self.ik_strength(part)
                    for i in np.flatnonzero(self.reach[k]):
                        v[:,g.knots[i]:g.knots[i+1]]+=self.strength[k][i]*shift[:,None]
                    continue
                # Propagate the actual rotation through the chain. A name such
                # as shoulder-cancel alone cannot tell which bone is cancelled.
                inc=turn(mul(units[k],x[:,sl]))
                delta=mul(inc,delta-piv[k])+piv[k]
                frame=inc@frame
                for name,(part,cur,ref,size) in self.landmarks.items():
                    if can_move(k,part):
                        self.prediction[name]=mul(frame,cur)+delta
                for i in np.flatnonzero(self.reach[k]):
                    stages[i]=(frame,delta)
            for i,(r,offset) in stages.items():
                points=v[:,g.knots[i]:g.knots[i+1]]
                points[:]=np.einsum('tij,tkj->tki',r,points)+offset[:,None]
        return v,piv,units

    def constrain(self,x):
        out=np.zeros_like(x)
        for k,sl in self.slices.items():
            u=x[:,sl]*self.scale[k]
            prev=self.prior.get(k,np.zeros_like(u))
            if k.endswith('IK'):
                u=bound(u+prev,self.limit[k])-prev
            else:
                if k in self.hinges:
                    rv,axis,sign=self.hinges[k]
                    orig=rv[:,axis]*sign
                    value=orig+sign*(prev[:,axis]+u[:,axis])
                    u[:,axis]=sign*(np.clip(value,np.minimum(0.,orig),
                        np.maximum(MAX_FLEX,orig))-orig)-prev[:,axis]
                if self.step>1:
                    # Re-linearise on the current pose. Limit the accumulated
                    # rotation in source space, not the sum of Euler angles.
                    r=turn(prev)
                    total=bound(matrix_vector(r@turn(u)),self.limit[k])
                    u=matrix_vector(r.transpose(0,2,1)@turn(total))
                else:
                    u=bound(u,self.limit[k])
            u[~self.motion_mask[k]]=0.
            out[:,sl]=u/self.scale[k]
        return self._flex(x,out)

    def _gesture_error(self,x):
        """Screen residuals of the wrists, palms and their shared gesture."""
        errors=[]
        palms={}
        visible=np.ones(self.d.n,bool)
        for s in 'LR':
            if s+'Palm' not in self.landmarks: continue
            frame=np.broadcast_to(np.eye(3),(self.d.n,3,3))
            offset=np.zeros((self.d.n,3))
            for k in controls_for(s+'Arm'):
                if k not in self.slices: continue
                p=mul(frame,self.pivots[k])+offset
                inc=turn(mul(frame@self.units[k],x[:,self.slices[k]]))
                offset=mul(inc,offset-p)+p
                frame=inc@frame
            for end in ('Hand','Palm'):
                name=s+end
                if name not in self.landmarks: continue
                _,cur,ref,size=self.landmarks[name]
                point=mul(frame,cur)+offset
                diff,_,valid=self.screen.difference(ref,point)
                visible &= valid
                errors.append(diff/size)
                if end=='Palm': palms[s]=diff
        if self.near_hands is not None and len(palms)==2:
            errors.append((palms['L']-palms['R'])*self.near_hands[:,None])
        return np.concatenate(errors,axis=1),visible

    def _flex(self,x,capped):
        """Use additional demonstrated elbow flexion only to recover the gesture.

        The cap still applies to swing and twist. Only the animated hinge axis
        can exceed that budget, without exceeding observed or anatomical bounds.
        Estimate the best fraction along that extra degree of freedom jointly
        for both arms, instead of flipping between two endpoint solutions.
        """
        if not self.visual or not self.gesture: return capped
        trial=capped.copy()
        changed=np.zeros(len(x),bool)
        for k,(rv,axis,sign) in self.hinges.items():
            if not k.endswith('Fore') or k[0]+'Palm' not in self.gesture: continue
            sl=self.slices[k]
            src=rv[:,axis]*sign
            prev=turn(self.prior.get(k,np.zeros_like(rv)))
            total=matrix_vector(prev@turn(x[:,sl]*self.scale[k]))
            safe=matrix_vector(prev@turn(capped[:,sl]*self.scale[k]))
            lo=np.minimum(src,max(0.,src.min()))
            hi=np.maximum(src,min(src.max(),MAX_FLEX))
            bend=sign*(np.clip(src+total[:,axis]*sign,lo,hi)-src)
            use=(bend*safe[:,axis]>safe[:,axis]**2)&self.motion_mask[k]
            use&=norm(total)>self.limit[k]
            if not use.any(): continue
            safe[use,axis]=bend[use]
            increment=matrix_vector(prev[use].transpose(0,2,1)@turn(safe[use]))
            trial[use,sl]=increment/self.scale[k]
            changed|=use
        if not changed.any(): return capped
        before,ok0=self._gesture_error(capped)
        after,ok1=self._gesture_error(trial)
        delta=after-before
        amount=np.clip(-np.sum(before*delta,axis=1)/np.maximum(np.sum(delta**2,axis=1),1.e-12),0.,1.)
        amount[~(changed&ok0&ok1)]=0.
        return capped+(trial-capped)*amount[:,None]

    @staticmethod
    def ik_strength(part):
        return .28 if part.endswith('Thigh') else .75 if part.endswith('Shin') else 1.

    def _landmarks(self):
        """Use the neutral rig's lever arms and palm width, never a model preset."""
        self.landmarks={}
        self.gesture={}
        base,d=self.base,self.d
        self.mask=np.zeros((d.n,self.width),bool)
        self.prior_units=np.zeros((d.n,self.width))
        for k,sl in self.slices.items():
            self.mask[:,sl]=self.motion_mask[k][:,None]
            if k in self.prior:
                self.prior_units[:,sl]=self.prior[k]/self.scale[k]
        self.preserve={chain:self.motion_mask[next(k for k in self.keys if self.chain[k]==chain)]
                       for chain in self.active}
        for side in 'LR':
            for start,middle,end in [('Arm','Fore','Hand'),('Thigh','Shin','Foot')]:
                root,mid,tip=(side+suffix for suffix in (start,middle,end))
                if any(k not in base.tags for k in (root,mid,tip)): continue
                length=np.mean([norm(base.pivot(u)[0]-base.pivot(v)[0])
                                for u,v in ((root,mid),(mid,tip))])
                if length<1.e-6: continue
                # A unit rotation sweeps an arc proportional to bone length.
                size=length*np.radians(max(SCALES[start]))
                if side+'IK' in self.keys and end=='Foot':
                    size=max(SCALES['IK'])
                if any(can_move(k,tip) for k in self.keys):
                    for name in (mid,tip):
                        self.landmarks[name]=(name,d.pivot(name),base.pivot(name),size)
                if end!='Hand' or not self.visual or tip not in base.vi: continue
                ids=base.vi[tip]
                if len(ids)<3: continue
                rest=base.x[0,ids]
                span=norm(rest-base.pivot(tip)[0]).max()
                # RMS spread across (not along) the hand. A pair of near hands
                # can move as a unit without incurring the relative-position cost.
                spread=np.sqrt(max(0.,np.linalg.eigvalsh(np.cov(rest.T))[-2]))
                if span<1.e-6 or spread<1.e-6: continue
                name=side+'Palm'
                ref=palm(base,side)
                self.landmarks[name]=(tip,ref if d is base else palm(d,side),ref,size)
                self.gesture[name]=(span,spread)
        self.near_hands=None
        if len(self.gesture)==2:
            a,b=[self.landmarks[k][2] for k in ('LPalm','RPalm')]
            span,spread=np.array(list(self.gesture.values())).sum(0)
            self.near_hands=1./np.sqrt(1.+(norm(a-b)/span)**2)/(spread*.5)

    def regularize(self,x,piv,units,speed,accel):
        """Normal equations around the evaluated pose, with a fixed source target.

        Blend the cost of the increment with total source error. This keeps
        the original stiffness even on pass one. Angles compose on SO(3).
        """
        reg=np.broadcast_to(np.eye(self.width),(self.d.n,self.width,self.width)).copy()
        bias=np.zeros_like(x)
        for key,sl in self.slices.items():
            if key.endswith('Hand'):
                reg[:,sl,sl]+=(24.*self.fine[:,None,None])*np.eye(3)
            if key in self.prior and self.fidelity:
                total=self.prior_units[:,sl]+x[:,sl]
                if not key.endswith('IK'):
                    total=matrix_vector(turn(self.prior[key])@turn(x[:,sl]*self.scale[key]))/self.scale[key]
                bias[:,sl]+=self.fidelity*(x[:,sl]-total)
        # Penalise the change in velocity/acceleration vs the source as well.
        # Linearise the temporal terms in the local bone coordinates.
        if self.prior and self.fidelity:
            for j,stencil,w in [(1,(-1.,1.),speed),(2,(1.,-2.,1.),accel)]:
                diff=np.diff(self.prior_units,n=j,axis=0)
                for i,v in enumerate(stencil):
                    bias[i:i+len(diff)]-=self.fidelity*w*v*diff
        def add(jac,error,weight):
            # ||J (y - x) + e||^2. Accumulate both sides of the system so
            # subsequent passes can move a previously corrected limb back.
            a=jac.transpose(0,2,1)
            reg[:]+=weight*(a@jac)
            bias[:]+=weight*mul(a,mul(jac,x)-error)
        screen={}
        for name,(part,cur,ref,size) in self.landmarks.items():
            pos=self.prediction[name]
            jac=np.zeros((self.d.n,3,self.width))
            for k,sl in self.slices.items():
                if not can_move(k,part): continue
                if k.endswith('IK'):
                    jac[:,:,sl]=self.ik_strength(part)*units[k]
                else:
                    jac[:,:,sl]=_skew(pos-piv[k])@units[k]
            jac*=self.mask[:,None,:]
            if not name.endswith('Palm'):
                goal=cur+self.fidelity*(ref-cur)
                add(jac/size,(pos-goal)/size,1.)
            if not self.visual: continue
            delta,view,valid=self.screen.difference(ref,pos)
            # Keep depth motion affordable. Ignore behind-camera points for
            # this term only. All contacts still enter the collision system.
            factor=self.screen.factor
            local_scale=norm(view).max(1)*factor
            gain=factor/np.maximum(1.,local_scale)
            j2=view@jac
            if name.endswith('Palm'):
                screen[name]=(j2,delta,valid,gain)
            add(j2*gain[:,None,None]/size,delta*gain[:,None]/size,self.visual)
        if self.near_hands is not None:
            ja,da,va,ga=screen['LPalm']
            jb,db,vb,gb=screen['RPalm']
            # The two hands must be subtracted in one common screen space,
            # even when their perspective depths are very different.
            w=self.near_hands*(va&vb)*np.minimum(ga,gb)
            add((ja-jb)*w[:,None,None],(da-db)*w[:,None],self.visual)
        bias[~self.mask]=0.
        for k,sl in self.slices.items():
            # Padding is available for smoothing, but must not independently
            # attract a resolved pose back through the original obstruction.
            bias[~self.needed[self.chain[k]],sl]=0.
        return reg,bias

    def system(self,r,piv,units,x):
        g=self.g
        visible=(r[:,:,0]>-1.e4)&(r[:,:,0]<self.target+3.)
        visible[~self.editable]=False
        ii,kk=np.where(visible)
        ids=g.links[kk]
        active=np.zeros(len(ii),bool)
        near_edit=np.zeros(len(ii),bool)
        for a in (0,1):
            for c in self.active:
                related=np.isin(ids[:,a],np.flatnonzero(np.array(g.chains)==c))
                active |= related & self.eligible[c][ii]
                near_edit |= related & self.preserve[c][ii]
        # Smoothing and cumulative pullback extend outside the contact run.
        # Protect previously clear neighbours there without opening new gaps
        # in joints whose original supports overlap.
        if not hasattr(self,'start_gaps'): self.start_gaps=r[:,:,0].copy()
        guard=~active[near_edit]
        ii,kk,ids=ii[near_edit],kk[near_edit],ids[near_edit]
        row=r[ii,kk]
        n=row[:,1:4]
        jac=np.zeros((len(ii),self.width))
        for a in (0,1):
            pos=row[:,4+3*a:7+3*a]
            for k,sl in self.slices.items():
                use=self.reach[k][ids[:,a]] & self.motion_mask[k][ii]
                t=ii[use]
                if not len(t): continue
                if k.endswith('IK'):
                    direction=n[use]*self.strength[k][ids[use,a],None]
                else:
                    direction=np.cross(pos[use]-piv[k][t],n[use])
                jac[use,sl]+=(1-2*a)*np.einsum('bi,bij->bj',direction,units[k][t])
        target=np.full(len(ii),self.target)
        weight=np.ones(len(ii))
        for j in np.unique(kk):
            mask=kk==j
            key=g.pairkey[j]
            dist=distance(*key)
            measured=self.weights.get(key)
            pressure=measured[ii[mask]] if measured is not None else np.zeros(mask.sum())
            # A neighbouring edit must not pull apart a pre-existing overlap.
            # A new, actionable contact on the same regions still takes priority.
            baseline=self.baseline_guards.get(key)
            if baseline is not None:
                guard[mask] |= baseline[ii[mask]] & (pressure<=0.)
            tier=1.7 if dist>2 else 1.22 if dist==2 else 1.
            weight[mask]=tier*(1.+np.minimum(1.,np.sqrt(pressure/100.)))
            # Neighbours not yet in conflict remain constraints when moving a
            # second limb, but do not ask a flexible proximal crease for 5 mm.
            if 'Torso' in key and any(k.endswith('Arm') for k in key):
                target[mask]=2.7
                if self.step>1: weight[mask]*=.65
            if g.chains[g.links[j,0]]==g.chains[g.links[j,1]]:
                weight[mask]*=.65
            if self.step>1:
                weight[mask]*=np.where(pressure>0.,1.8,1.)
                target[mask]+=np.where(pressure>0.,.4,0.)
        gap0=self.start_gaps[ii[guard],kk[guard]]
        target[guard]=np.minimum(target[guard],np.where(gap0<-1.e4,self.target,gap0))
        rhs=target-row[:,0]+np.einsum('ij,ij->i',jac,x[ii])
        keep=norm(jac)>1.e-6
        return jac[keep],ii[keep],rhs[keep],weight[keep]

    def _skin_constraints(self):
        """Pull residual contact patches off the real, blended shoulder skin.

        Linearise once about the evaluated pose. Keep the constraint fixed
        throughout the inner solve so the penetration is not applied twice.
        """
        indices=[]
        rows=[]
        targets=[]
        gains=[]
        for t,contacts in enumerate(self.records):
            if not self.editable[t]: continue
            for e in contacts.values():
                if 'direction' not in e: continue
                if e['kind']=='contained' or e['policy']!='strict': continue
                axis=np.asarray(e['direction'])
                loc=np.asarray(e['center'])
                row=np.zeros(self.width)
                for sign,part in ((1,e['a']),(-1,e['b'])):
                    for role,sl in self.slices.items():
                        if not can_move(role,part) or not self.motion_mask[role][t]: continue
                        if role.endswith('IK'):
                            response=axis*(.28 if part.endswith('Thigh') else .75 if part.endswith('Shin') else 1.)
                        else:
                            response=np.cross(loc-self.pivots[role][t],axis)
                        row[sl]+=sign*(response@self.units[role][t])
                if norm(row)<.01: continue
                near=e['grade']=='danger'
                axilla=e['kind']=='axilla'
                target=2.65-e['gap'] if near else 2.6+e['depth']
                if e['grade']=='watch':
                    # Unilateral bound: retaining the present gap costs zero.
                    # A previously safe contact must still have 2 mm to spare.
                    target=2.-e['gap']
                    gain=1.65
                elif axilla:
                    target=min(5.5,target)
                    gain=.64 if near else 1.12
                else:
                    # Do not truncate measured penetration between independent
                    # regions to the small correction budget of a shared joint.
                    # The angular and IK bounds still apply to the entire edit.
                    if e['kind']!='independent':
                        target=min(16.,target)
                    gain=1.65 if near else 2.1
                hint=self.intent.get((e['a'],e['b']))
                if hint is not None:
                    # A local outward normal can point back into a deep
                    # crossing. Keep its measured depth but temper opposition.
                    gain*=max(.2,1.+min(0.,float(axis@hint[t])))
                indices.append(t)
                rows.append(row)
                targets.append(target)
                gains.append(gain)
        if not indices: return None
        return np.array(rows),np.array(indices),np.array(targets),np.array(gains)

    def plan(self,progress=None):
        if not self.width: return {}
        x=np.zeros((self.d.n,self.width))
        feedback=self._skin_constraints() if self.step>1 else None
        speed,accel=12.,58.
        count=7 if self.step==1 else 5
        # Newton linearisations are internal to a single proposal. Only a
        # complete new Blender evaluation counts as another repair iteration.
        for inner in range(count):
            def report(part):
                if progress: progress(round(100*(inner+part)/count),100)
            report(0.)
            p,piv,units=self.geometry(x)
            report(.25)
            results=_support(p,self.g.lengths,self.g.links,9.,7. if not inner else 3.,self.guidance)
            self._steer(p,results)
            del p
            report(.5)
            jac,t,rhs,weights=self.system(results,piv,units,x)
            del results
            reg,bias=self.regularize(x,piv,units,speed,accel)
            if feedback:
                fj,ft,fr,fg=feedback
                t=np.r_[t,ft]
                order=np.argsort(t,kind='stable')
                jac=np.vstack((jac,fj))[order]
                t=t[order]
                rhs=np.r_[rhs,fr][order]
                weights=np.r_[weights,fg][order]
            if not len(t): break
            proposed=_fit(jac,t,rhs,reg,x,weights,speed=speed,accel=accel,bias=bias,free=self.mask,
                          trust=1.7+inner*(1. if self.step==1 else 2.),
                          progress=lambda i,n:report(.75+.25*i/n))
            y=self.constrain(proposed)
            if inner: y=self.constrain(x+.84*(y-x))
            delta=abs(y-x).max()
            x=y
            if delta<.0002: break
        result={}
        for k,sl in self.slices.items():
            v=x[:,sl]*self.scale[k]
            prev=self.prior.get(k,np.zeros_like(v))
            if self.step>1 and not k.endswith('IK'):
                value=matrix_vector(turn(prev)@turn(v))
            else: value=prev+v
            value[norm(v)<1.e-7]=prev[norm(v)<1.e-7]
            value[~self.editable]=0.
            if norm(value).max()>1.e-6:
                result[k]=value
        if progress: progress(100,100)
        return {**self.prior,**result}
