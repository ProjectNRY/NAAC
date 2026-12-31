// SPDX-License-Identifier: LicenseRef-NGPL-3.0
// Oriented point-in-shell quadrature for real skin triangles. Closed caps
// supply the inside test only. Each row describes one source triangle.
#include <algorithm>
#include <chrono>
#include <cmath>
#include <vector>
#include <numeric>
#include <cstdint>
#include <cstring>
using namespace std;
#ifdef _WIN32
#define CC_PUBLIC extern "C" __declspec(dllexport)
#else
#define CC_PUBLIC extern "C" __attribute__((visibility("default")))
#endif
namespace patches {
struct V {
    double x,y,z;
    double operator[](int i)const{return i?i==1?y:z:x;}
    V operator+(V b)const{return{x+b.x,y+b.y,z+b.z};}
    V operator-(V b)const{return{x-b.x,y-b.y,z-b.z};}
    V operator*(double w)const{return{x*w,y*w,z*w};}
    double dot(V b)const{return x*b.x+y*b.y+z*b.z;}
    V cross(V b)const{return{y*b.z-z*b.y,z*b.x-x*b.z,x*b.y-y*b.x};}
    double sq()const{return dot(*this);}
};
V lo(V a,V b){return {min(a.x,b.x),min(a.y,b.y),min(a.z,b.z)};}
V hi(V a,V b){return {max(a.x,b.x),max(a.y,b.y),max(a.z,b.z)};}
struct Tri {
    V a,b,c;
    V center()const{return (a+b+c)*(1./3);}
    double dist2(V p)const{
        V ab=b-a,ac=c-a,ap=p-a;
        double d1=ab.dot(ap),d2=ac.dot(ap);
        if(d1<=0&&d2<=0)return ap.sq();
        V bp=p-b;
        double d3=ab.dot(bp),d4=ac.dot(bp);
        if(d3>=0&&d4<=d3)return bp.sq();
        double vc=d1*d4-d3*d2;
        if(vc<=0&&d1>=0&&d3<=0&&d1>d3)return (ap-ab*(d1/(d1-d3))).sq();
        V cp=p-c;
        double d5=ab.dot(cp),d6=ac.dot(cp);
        if(d6>=0&&d5<=d6)return cp.sq();
        double vb=d5*d2-d1*d6;
        if(vb<=0&&d2>=0&&d6<=0&&d2>d6)return (ap-ac*(d2/(d2-d6))).sq();
        double va=d3*d6-d5*d4;
        double u=d4-d3,v=d5-d6;
        if(va<=0&&u>=0&&v>=0&&u+v>0)return (bp-(c-b)*(u/(u+v))).sq();
        V n=ab.cross(ac);
        return n.sq()>1e-20?pow(ap.dot(n),2)/n.sq():min({ap.sq(),bp.sq(),cp.sq()});
    }
    int crossing(V p,V dir)const{
        V u=b-a,v=c-a,h=dir.cross(v);
        double det=u.dot(h);
        if(abs(det)<1e-12)return 0;
        V s=p-a;
        double f=s.dot(h)/det;
        if(f<0||f>1)return 0;
        V q=s.cross(u);
        double g=dir.dot(q)/det;
        if(g<0||g+f>1)return 0;
        return v.dot(q)/det>1.e-7?(det<0?1:-1):0;
    }
};
struct Box {
    V l={1e30,1e30,1e30},h={-1e30,-1e30,-1e30};
    void add(const Tri& t){l=lo(l,lo(t.a,lo(t.b,t.c)));h=hi(h,hi(t.a,hi(t.b,t.c)));}
    void add(const Box& b){l=lo(l,b.l);h=hi(h,b.h);}
    double area()const{V d=h-l;return d.x*d.y+d.x*d.z+d.y*d.z;}
    double dist2(V p)const{return hi(hi(l-p,p-h),V{0,0,0}).sq();}
    bool hit(V p,V inv)const{
        V a=l-p,b=h-p;
        return min({b.x*inv.x,b.y*inv.y,b.z*inv.z})>=max({a.x*inv.x,a.y*inv.y,a.z*inv.z,0.});
    }
    bool touches(const Box& b)const{
        V a=hi(l-b.h,b.l-h);
        return max({a.x,a.y,a.z})<=0;
    }
};
struct Node {Box box; int i,j,m=-1,n=-1;};
struct Shell {
    vector<Tri> data;
    int real=0;
    double builtArea=0.;
    bool refitted=false;
    uint64_t buildNs=0,refitNs=0;
    vector<int> ix;vector<Node> nodes;
    V dir={1.,.716519453301,.35805214122};
    V inv={1./dir.x,1./dir.y,1./dir.z};
    // Own the geometry: the producer reuses its input arrays between calls.
    int prepare(const Tri* a,int k,int r,bool reuse){
        buildNs=refitNs=0;
        bool rebuild=!reuse || nodes.empty() || real!=r || data.size()!=size_t(k);
        if(!rebuild && memcmp(data.data(),a,k*sizeof(Tri))==0)return 2;
        data.assign(a,a+k);real=r;
        if(!rebuild){
            auto start=chrono::steady_clock::now();
            double cost=0.;
            for(auto it=nodes.rbegin();it!=nodes.rend();++it){
                auto& n=*it;n.box=Box{};
                if(n.m<0){
                    for(int p=n.i;p<n.j;++p)n.box.add(data[ix[p]]);
                }else{
                    n.box.add(nodes[n.m].box);n.box.add(nodes[n.n].box);
                }
                cost+=n.box.area();
            }
            refitNs=chrono::duration_cast<chrono::nanoseconds>(chrono::steady_clock::now()-start).count();
            if(cost<=1.45*builtArea){refitted=true;return 1;}
        }
        rebuildTree();
        return 0;
    }
    void rebuildTree(){
        auto start=chrono::steady_clock::now();
        refitted=false;
        int k=int(data.size());
        ix.resize(k);iota(ix.begin(),ix.end(),0);
        nodes.clear();nodes.reserve(k*2);build(0,k);
        builtArea=0.;
        for(const auto& n:nodes)builtArea+=n.box.area();
        buildNs+=chrono::duration_cast<chrono::nanoseconds>(chrono::steady_clock::now()-start).count();
    }
    int build(int i,int j){
        int index=(int)nodes.size();
        nodes.emplace_back();auto &n=nodes.back();n.i=i;n.j=j;
        for(int k=i;k<j;k++)n.box.add(data[ix[k]]);
        if(j-i>6){
            V e=n.box.h-n.box.l;
            int ax=e.x>e.y?(e.x>e.z?0:2):(e.y>e.z?1:2),mid=(i+j)/2;
            nth_element(ix.begin()+i,ix.begin()+mid,ix.begin()+j,[&](int a,int b){
                return data[a].center()[ax]<data[b].center()[ax];
            });
            n.m=build(i,mid);n.n=build(mid,j);
        }
        return index;
    }
    int winding(V p,int id=0)const{
        const auto &n=nodes[id];
        if(!n.box.hit(p,inv))return 0;
        if(n.m>=0)return winding(p,n.m)+winding(p,n.n);
        int v=0;
        for(int k=n.i;k<n.j;k++)v+=data[ix[k]].crossing(p,dir);
        return v;
    }
    void nearest(V p,int id,double& best,int &face,bool& tied)const{
        const auto &n=nodes[id];
        double lower=n.box.dist2(p);
        if(refitted ? lower>best+1.e-10 : lower>=best)return;
        if(n.m<0){
            for(int k=n.i;k<n.j;k++){
                double ds=data[ix[k]].dist2(p);
                if(ds<best){best=ds;face=ix[k];tied=false;}
                else if(ds==best && (ix[k]<real)!=(face<real))tied=true;
            }
        } else {
            int m=n.m,l=n.n;
            if(nodes[l].box.dist2(p)<nodes[m].box.dist2(p))swap(m,l);
            nearest(p,m,best,face,tied);nearest(p,l,best,face,tied);
        }
    }
    void closest(V p,double& best,int& face){
        bool tied=false;
        nearest(p,0,best,face,tied);
        // Equal distances to the real skin and a closure fan must be resolved
        // in exactly the original build order. Rebuild lazily on the first tie.
        if(refitted && tied && best>1.e-10){
            rebuildTree();
            best=1.e30;face=-1;tied=false;
            nearest(p,0,best,face,tied);
        }
    }
};
struct Measure {double area=0,depth=0,cap=0; V center={},deep={};};
static_assert(sizeof(Measure)==9*sizeof(double));
static_assert(sizeof(Tri)==9*sizeof(double));

void calc(const Tri& t,Shell& shell,bool cut,double step,Measure& r) {
    Box bb;bb.add(t);
    if(!bb.touches(shell.nodes[0].box))return;
    V a=t.b-t.a,b=t.c-t.a;
    double area=.5*sqrt(a.cross(b).sq());
    if(area<1.e-10)return;
    int n=cut?min(128,max(3,int(ceil(sqrt(max({a.sq(),b.sq(),(a-b).sq()}))/step)))):1;
    if(!cut){
        V c=t.center();
        if(shell.nodes[0].box.dist2(c)>1e-16||shell.winding(c)<=0)return;
        n=2;
    }
    auto sample=[&](V p){
        if(shell.nodes[0].box.dist2(p)>1.e-16 || shell.winding(p)<=0)return;
        double dd=1.e30;int face=-1;shell.closest(p,dd,face);
        if(dd<=1.e-10)return;
        double w=area/(n*n);
        r.area+=w;r.center=r.center+p*w;
        if(face>=shell.real)r.cap+=w;
        if(dd>r.depth*r.depth){r.depth=sqrt(dd);r.deep=p;}
    };
    a=a*(1./n);b=b*(1./n);
    for(int i=0;i<n;++i)for(int j=0;j<n-i;++j){
        V o=t.a+a*i+b*j;
        sample(o+(a+b)*(1./3));
        if(i+j+1<n)sample(o+(a+b)*(2./3));
    }
}
}
using namespace patches;
CC_PUBLIC int cc_patches(int n,int m,int real,double step,const Tri* src,const Tri* dst,
                          const uint8_t* cuts,Measure* out,int slot,uint64_t* stats) {
    if(!src||!dst||!cuts||!out||n<1||real<1||m<real||!isfinite(step)||step<.01)return -1;
    try{
        // Bounded slots correspond to anatomical target regions, not frame IDs.
        // Arbitrary composite shells and changed triangulations use a fresh tree.
        static thread_local vector<Shell> shelves;
        bool reuse=slot>=0 && slot<32;
        if(reuse && shelves.size()<=size_t(slot))shelves.resize(slot+1);
        Shell fresh;
        Shell& shell=reuse?shelves[slot]:fresh;
        int mode=shell.prepare(dst,m,real,reuse);
        bool refitted=shell.refitted;
        for(int i=0;i<n;++i){
            out[i]=Measure{};
            calc(src[i],shell,cuts[i]!=0,step,out[i]);
        }
        if(stats){
            ++stats[mode];if(refitted && !shell.refitted)++stats[0];
            stats[3]+=shell.buildNs;stats[4]+=shell.refitNs;
        }
    }catch(...){return -2;}
    return 0;
}
