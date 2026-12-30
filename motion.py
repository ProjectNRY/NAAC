"""Coupled, bounded proposals for articulated MMD limbs in world millimetres."""
import ctypes as ct
from pathlib import Path
import os
import numpy as np

from .kinematics import norm, unit, turn, mul, bound
from .anatomy import distance, CHAINS, finger_envelope


def _support(x, lengths, pairs, radius, memory):
    if not len(pairs):
        return np.empty((len(x),0,10))
    lib = ct.CDLL(str(Path(__file__).with_name(
        'CharacterMotion.dll' if os.name=='nt' else 'CharacterMotion.so')))
    call = lib.cc_support
    call.argtypes = [ct.c_int]*4 + [ct.c_double]*2 + [ct.c_void_p]*4
    call.restype = ct.c_int
    bounds = np.r_[0, np.cumsum(lengths)].astype(np.int32)
    pairs = np.ascontiguousarray(pairs, np.int32).reshape(-1,2)
    assert x.ndim == 3 and x.shape[2] == 3
    x = np.ascontiguousarray(x, np.float64)
    out = np.empty((len(x), len(pairs), 10), np.float64)
    code = call(len(x),x.shape[1],len(lengths),len(pairs),radius,memory,
                x.ctypes.data,bounds.ctypes.data,pairs.ctypes.data,out.ctypes.data)
    if code:
        raise ValueError(f"运动分区几何数据不正确 ({code})")
    return out


def _temporal(h, b, speed=5., accel=22.):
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
    buff[0,:p] += 1.e7
    result=np.array(b,dtype='f8',order='C',copy=True)
    band=np.ascontiguousarray(buff.T)
    lib=ct.CDLL(str(Path(__file__).with_name(
        'CharacterMotion.dll' if os.name=='nt' else 'CharacterMotion.so')))
    solve=lib.cc_band
    solve.argtypes=[ct.c_int,ct.c_int,ct.c_void_p,ct.c_void_p]
    solve.restype=ct.c_int
    err=solve(n*p,band.shape[1],band.ctypes.data,result.ctypes.data)
    if err:
        raise RuntimeError(f'动作平滑矩阵不可解 ({err})')
    result[0,:] = 0.
    return result


def _fit(jac, frame, rhs, reg, prev, weights, speed=5., accel=22., trust=.45):
    """Active-set least squares; upper bounds are applied in pose space."""
    n,p = prev.shape
    linear = jac/np.maximum(norm(jac)[:,None]*.016+1.15,1.e-6)
    threshold = rhs/(norm(jac)*.016+1.15)
    linear *= weights[:,None]
    threshold *= weights
    x = prev.copy()
    H = reg+np.eye(p)*trust
    for step in range(7):
        active = np.einsum('ij,ij->i',linear,x[frame]) < threshold
        a,b,f = linear[active],threshold[active],frame[active]
        e = H.copy()
        v = prev*trust
        if len(f):
            # Contacts arrive in frame order.
            blocks=np.r_[0,1+np.flatnonzero(np.diff(f))]
            e[f[blocks]] += np.add.reduceat(a[:,:,None]*a[:,None,:],blocks,axis=0)
            v[f[blocks]] += np.add.reduceat(a*b[:,None],blocks,axis=0)
        xn = _temporal(e,v,speed,accel)
        if np.max(abs(xn-x))<1.e-4:
            x=xn
            break
        # Restrict a Newton step so that crossing active sets does not oscillate.
        delta = xn-x
        a0 = np.einsum('ij,ij->i',linear,x[frame])-threshold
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
                    sel=d.weights[v][:,ids].sum(1)>.03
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


# Degrees per normalized parameter and maximum angular excursion from source.
# IK parameters instead use a world-space displacement in millimetres.
SCALES={'Shoulder':(4.,3.,4.),'Arm':(12.,13.,12.),'Fore':(12.,2.,3.),'Hand':(10.,10.,10.),
        'Thigh':(5.,5.,5.),'Shin':(6.,1.,1.),'Foot':(4.,4.,4.),'IK':(8.,8.,8.)}
LIMITS={'Shoulder':10.,'Arm':26.,'Fore':22.,'Hand':19.,
        'Thigh':10.,'Shin':12.,'Foot':8.,'IK':18.}


class MotionFit:
    """Each outer pass starts from the last *evaluated* skin and its poses."""
    def __init__(self,d,base,records,available,prior,step,*,protected=None):
        self.d,self.base,self.step=d,base,step
        self.g=g=Parts(d,refined=step>=3)
        self.records=records
        if protected is None:
            protected=np.array([row.get(('LHand','RHand'),{}).get('finger_contact',False)
                                for row in records],dtype=bool)
        self.fine=finger_envelope(protected,d.fps)
        enabled={k for k in available if k in d.tags}
        required=set()
        self.eligible={k:np.zeros(d.n,bool) for k in g.nodes}
        self.requested=[]
        self.weights={}
        for t,contacts in enumerate(records):
            for pair,e in contacts.items():
                if e['priority']<=0: continue
                keys=movers(e,enabled)
                if not keys: continue
                self.requested.append((t,*pair))
                for chain in g.nodes:
                    if any(k in controls_for(chain) for k in keys):
                        required.add(chain)
                        self.eligible[chain][t]=True
                self.weights.setdefault(pair,np.zeros(d.n))[t]=e['priority']
        for k,mask in self.eligible.items():
            self.eligible[k]=_width(mask,3)
            self.eligible[k][0]=False
        self.active=sorted(required)
        self.keys=[key for chain in self.active for key in controls_for(chain) if key in enabled]
        self.width=len(self.keys)*3
        if not self.width: return
        g.pairs(self.active)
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
            self.motion_mask[k][0]=False
            self.strength[k]=self.reach[k].astype(float)
            if is_ik:
                self.strength[k]*=np.select([g.level==0,g.level==1],[.28,.75],1.)
        self.target=3.45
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
                best=np.argmin((score**2).sum(0)+score.max(0)**2)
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
        v=np.ascontiguousarray(d.x[:,g.index])
        piv,units={},{}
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
                    for i in np.flatnonzero(self.reach[k]):
                        v[:,g.knots[i]:g.knots[i+1]]+=self.strength[k][i]*shift[:,None]
                    continue
                # Propagate the actual rotation through the chain. A name such
                # as shoulder-cancel alone cannot tell which bone is cancelled.
                inc=turn(mul(units[k],x[:,sl]))
                delta=mul(inc,delta-piv[k])+piv[k]
                frame=inc@frame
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
                        np.maximum(np.deg2rad(148.),orig))-orig)-prev[:,axis]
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
        return out

    def regularize(self):
        reg=np.broadcast_to(np.eye(self.width),(self.d.n,self.width,self.width)).copy()
        for key,sl in self.slices.items():
            if key.endswith('Hand'):
                reg[:,sl,sl]+=(24.*self.fine[:,None,None])*np.eye(3)
        for chain in self.active:
            s=chain[0]
            for joint,limit in ([('Fore',39.),('Hand',39.)] if chain.endswith('Arm')
                                 else [('Shin',19.),('Foot',10.)]):
                name=s+joint
                if name not in self.d.tags: continue
                p=self.d.pivot(name)
                jac=np.zeros((self.d.n,3,self.width))
                for k,sl in self.slices.items():
                    if not can_move(k,name): continue
                    if k.endswith('IK'):
                        jac[:,:,sl]=self.units[k]/limit
                    else:
                        jac[:,:,sl]=_skew(p-self.pivots[k])@self.units[k]/limit
                reg+=jac.transpose(0,2,1)@jac
        return reg

    def system(self,r,piv,units,x):
        g=self.g
        visible=(r[:,:,0]>-1.e4)&(r[:,:,0]<self.target+3.)
        visible[0]=False
        ii,kk=np.where(visible)
        ids=g.links[kk]
        active=np.zeros(len(ii),bool)
        for a in (0,1):
            for c in self.active:
                active |= np.isin(ids[:,a],np.flatnonzero(np.array(g.chains)==c)) & self.eligible[c][ii]
        ii,kk,ids=ii[active],kk[active],ids[active]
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
            for e in contacts.values():
                if not e['priority'] or 'direction' not in e: continue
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
                if axilla:
                    target=min(5.5,target)
                    gain=.64 if near else 1.12
                else:
                    target=min(16.,target)
                    gain=1.65 if near else 2.1
                indices.append(t)
                rows.append(row)
                targets.append(target)
                gains.append(gain)
        if not indices: return None
        return np.array(rows),np.array(indices),np.array(targets),np.array(gains)

    def plan(self):
        if not self.width: return {}
        x=np.zeros((self.d.n,self.width))
        reg=self.regularize()
        feedback=self._skin_constraints() if self.step>=4 else None
        # Newton linearisations are internal to a single proposal. Only a
        # complete new Blender evaluation counts as another repair iteration.
        for inner in range(7 if self.step==1 else 5):
            p,piv,units=self.geometry(x)
            results=_support(p,self.g.lengths,self.g.links,9.,7. if not inner else 3.)
            self._steer(p,results)
            del p
            jac,t,rhs,weights=self.system(results,piv,units,x)
            if feedback:
                fj,ft,fr,fg=feedback
                t=np.r_[t,ft]
                order=np.argsort(t,kind='stable')
                jac=np.vstack((jac,fj))[order]
                t=t[order]
                rhs=np.r_[rhs,fr][order]
                weights=np.r_[weights,fg][order]
            if not len(t): break
            proposed=_fit(jac,t,rhs,reg,x,weights,speed=12.,accel=58.,
                          trust=1.7+inner*(1. if self.step==1 else 2.))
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
            if norm(value).max()>1.e-6:
                result[k]=value
        return {**self.prior,**result}
