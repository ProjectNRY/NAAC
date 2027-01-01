// SPDX-License-Identifier: LicenseRef-NGPL-3.0
// C++17. Double precision, millimetres. Only the hierarchy is reusable.
#include <algorithm>
#include <chrono>
#include <cmath>
#include <vector>
#include <cstdint>
#include <cstdio>
#include <numeric>
#include <cstring>
#include <limits>
#include <stdexcept>
using namespace std;
struct V {
    double x,y,z;
    double at(int i) const {return i==0?x:i==1?y:z;}
    V operator+(V b)const{return {x+b.x,y+b.y,z+b.z};}
    V operator-(V b)const{return {x-b.x,y-b.y,z-b.z};}
    V operator*(double b)const{return {x*b,y*b,z*b};}
    double dot(V b)const{return x*b.x+y*b.y+z*b.z;}
    V cross(V b)const{return {y*b.z-z*b.y,z*b.x-x*b.z,x*b.y-y*b.x};}
    double len2()const{return dot(*this);}
    V unit()const{return (*this)*(1./sqrt(max(len2(),1e-30)));}
};
V low(V a,V b){return {min(a.x,b.x),min(a.y,b.y),min(a.z,b.z)};}
V high(V a,V b){return {max(a.x,b.x),max(a.y,b.y),max(a.z,b.z)};}
struct Box{
    V l={1e20,1e20,1e20},h={-1e20,-1e20,-1e20};
    void add(V p){l=low(l,p);h=high(h,p);}
    void add(const Box& b){l=low(l,b.l);h=high(h,b.h);}
    double area()const{V d=h-l;return d.x*d.y+d.x*d.z+d.y*d.z;}
    double gap2(const Box& b)const{
        V a=high(high(l-b.h,b.l-h),V{0,0,0});
        return a.len2();
    }
};
struct Face {int32_t i[3];};
struct Tri{
    V p[3],n;
    int weld[3];
    Box box;
    V center()const{return (p[0]+p[1]+p[2])*(1./3);}
};
struct Result{
    double d=1e50;V a{},b{};
    void update(V x,V y){
        double k=(x-y).len2();if(k<d){d=k;a=x;b=y;}
    }
};
inline double sat(double x){return max(0.,min(1.,x));}
inline void point_face(V p,const Tri& t,bool flip,Result& r){
    V q=p-t.n*((p-t.p[0]).dot(t.n));
    for(int j=0;j<3;j++)
        if((t.p[(j+1)%3]-t.p[j]).cross(q-t.p[j]).dot(t.n)<-1e-10)return;
    if(flip)r.update(q,p);else r.update(p,q);
}
inline void edge_edge(V p,V q,V u,V v,Result& r){
    V a=q-p,b=v-u,c=p-u;
    double aa=a.len2(),bb=b.len2(),ab=a.dot(b),bc=b.dot(c),ac=a.dot(c),s=0,t=0;
    if(aa<1e-24)t=bb>1e-24?sat(bc/bb):0;
    else if(bb<1e-24)s=sat(-ac/aa);
    else{
        double k=aa*bb-ab*ab;
        s=k>1e-15*aa*bb?sat((ab*bc-ac*bb)/k):0;
        t=(ab*s+bc)/bb;
        if(t<0){t=0;s=sat(-ac/aa);}
        else if(t>1){t=1;s=sat((ab-ac)/aa);}
    }
    r.update(p+a*s,u+b*t);
}
// Intersect each triangle with the other's plane. Positive overlap of both open straddles is a true crossing.
struct Cut{double lo=1e50,hi=-1e50;V v{};
 void insert(V x,V e){double w=x.dot(e);lo=min(lo,w);hi=max(hi,w);v=x;}
};
inline bool plane_cut(const Tri& a,const Tri& b,V e,Cut& out){
    double u[3];for(int k=0;k<3;++k)u[k]=(a.p[k]-b.p[0]).dot(b.n);
    if(min(u[0],min(u[1],u[2]))>=-1e-8||max(u[0],max(u[1],u[2]))<=1e-8)return false;
    for(int k=0;k<3;k++){
        int j=(k+1)%3;
        if(u[k]*u[j]<0)out.insert(a.p[k]+(a.p[j]-a.p[k])*(u[k]/(u[k]-u[j])),e);
        else if(u[k]==0)out.insert(a.p[k],e);
    }
    return true;
}
inline double crossing(const Tri& a,const Tri& b,Result& r){
    auto e=a.n.cross(b.n);if(e.len2()<1e-24)return 0;
    e=e.unit();Cut A,B;
    if(!plane_cut(a,b,e,A)||!plane_cut(b,a,e,B))return 0;
    double l=max(A.lo,B.lo),h=min(A.hi,B.hi);
    if(h<=l+1e-7)return 0;
    r.a=r.b=A.v+e*(.5*(l+h)-A.v.dot(e));r.d=0;return h-l;
}
struct Node{int a=-1,b=-1,i=0,j=0,region=-1;Box box;};
struct Record {
    int32_t i,j;
    double distance,length;
    float pointA[3],pointB[3],normalA[3],normalB[3];
};
static_assert(sizeof(Record)==72,"layout");
struct Tree{
    vector<Tri> tris;
    vector<int> perm;
    vector<Node> tree;
    vector<Record> out;
    vector<Face> topology;
    double builtArea=0.;
    uint64_t builds=0,refits=0,visits=0,tests=0;
    uint64_t buildNs=0,refitNs=0;
    const int *ind,*edges,*part;
    const uint8_t* policy;
    int regions,capacity;
    double radius2;
    int total=0;
    // Whole-action reports retain all cuts. Within a single non-repairable
    // region they consume only the closest gap and the F0 repetition flag.
    const int64_t *baseCuts=nullptr,*baseNear=nullptr;
    int cutCount=-1,nearCount=0;
    vector<double> limits;
    bool reduced()const{return cutCount>=0;}
    int commonRegion(int lo,int hi)const{
        int r=part[perm[lo]];
        for(int k=lo+1;k<hi;++k)if(part[perm[k]]!=r)return -1;
        return r;
    }
    int commonChildren(const Node& n)const{
        int r=tree[n.a].region;
        return r==tree[n.b].region?r:-1;
    }
    void tighten(int r,int i,int j,double d2,bool cut){
        double& bound=limits[r];
        if(bound==0 || (!cut && d2>=bound))return;
        const int64_t key=int64_t(i)*int64_t(tris.size())+j;
        // A potentially muted pair must never become the only witness.
        // Re-triangulation can only make this conservative check less tight.
        if(cutCount && binary_search(baseCuts,baseCuts+cutCount,key))return;
        if(cut){bound=0;return;}
        // Keep all gaps <2 mm until at least one is demonstrably new.
        // Earlier witnesses remain in out, even if a closer gap is found.
        double keep=d2+1.e-10;
        if(bound>=4. && keep<4. && nearCount &&
           binary_search(baseNear,baseNear+nearCount,key))keep=4.;
        bound=min(bound,keep);
    }
    int build(int lo,int hi){
        int id=(int)tree.size();
        tree.emplace_back();
        tree[id].i=lo;tree[id].j=hi;
        for(int k=lo;k<hi;k++)tree[id].box.add(tris[perm[k]].box);
        if(hi-lo<=5){
            tree[id].region=commonRegion(lo,hi);
            return id;
        }
        V s=tree[id].box.h-tree[id].box.l;
        int ax=s.x>=s.y&&s.x>=s.z?0:(s.y>=s.z?1:2);
        int mid=(lo+hi)/2;
        nth_element(perm.begin()+lo,perm.begin()+mid,perm.begin()+hi,[&](int i,int j){return tris[i].center().at(ax)<tris[j].center().at(ax);});
        int left=build(lo,mid),right=build(mid,hi);tree[id].a=left;tree[id].b=right;
        tree[id].region=commonChildren(tree[id]);
        return id;
    }
    bool nearby(const Tri& a,const Tri& b)const{
        for(int v:a.weld){
            for(int j=ind[v];j<ind[v+1];j++){
                int w=edges[j];if(w==b.weld[0]||w==b.weld[1]||w==b.weld[2])return true;
            }
        }
        return false;
    }
    void check(int i,int j){
        ++tests;
        if(i>j)swap(i,j);
        const Tri &a=tris[i],&b=tris[j];
        const int u=part[i],v=part[j];
        int mode=policy[u*regions+v];
        if(!mode || a.n.len2()<.99 || b.n.len2()<.99)return;
        const bool same=reduced() && u==v;
        const double bound=same?limits[u]:radius2;
        double box=a.box.gap2(b.box);if(box>bound)return;
        Result hit;
        double len=box==0?crossing(a,b,hit):0;
        if(!len){
            // Only clearances depend on the facing rule. Most nearby skin
            // faces fail it, so reject those before walking welded neighbours.
            if(bound==0 || mode==3 || (mode==2 && a.n.dot(b.n)>.5))return;
            // A shared corner does not rule out an interior crossing.
            for(int u:a.weld)for(int v:b.weld)if(u==v)return;
            // For local sheet neighbours, an ordinary mesh step is not a clearance.
            if(nearby(a,b))return;
            for(int k=0;k<3;k++){
                point_face(a.p[k],b,false,hit);point_face(b.p[k],a,true,hit);
                for(int h=0;h<3;h++)
                    edge_edge(a.p[k],a.p[(k+1)%3],b.p[h],b.p[(h+1)%3],hit);
            }
            if(hit.d>bound)return;
        }
        if(!len && mode==2 && hit.d>1e-15){
            V dir=(hit.b-hit.a).unit();
            if(dir.dot(a.n)<.05 || dir.dot(b.n)>-.05)return;
        }
        if(same)tighten(u,i,j,hit.d,len>0);
        if(total==numeric_limits<int>::max())throw overflow_error("too many contacts");
        ++total;
        if(total<=capacity){
            Record rec{};
            rec.i=i;rec.j=j;rec.distance=sqrt(hit.d);rec.length=len;
            for(int k=0;k<3;++k){
                rec.pointA[k]=(float)hit.a.at(k);rec.pointB[k]=(float)hit.b.at(k);
                rec.normalA[k]=(float)a.n.at(k);rec.normalB[k]=(float)b.n.at(k);
            }
            out.push_back(rec);
        }
    }
    void visit(int i,int j){
        ++visits;
        const Node& a=tree[i];const Node& b=tree[j];
        const double bound=reduced() && a.region>=0 && a.region==b.region ?
            limits[a.region]:radius2;
        if(a.box.gap2(b.box)>bound)return;
        if(a.a<0 && b.a<0){
            for(int k=a.i;k<a.j;k++)
                for(int l=i==j?k+1:b.i;l<b.j;l++)check(perm[k],perm[l]);
        }else if(i==j){
            visit(a.a,a.a);visit(a.a,a.b);visit(a.b,a.b);
        }else if(a.a>=0 && (b.a<0||a.j-a.i>=b.j-b.i)){
            visit(a.a,j);visit(a.b,j);
        }else{
            visit(i,b.a);visit(i,b.b);
        }
    }
    double refit(){
        double cost=0.;
        for(auto it=tree.rbegin();it!=tree.rend();++it){
            Node& node=*it;
            node.box=Box{};
            if(node.a<0){
                node.region=commonRegion(node.i,node.j);
                for(int k=node.i;k<node.j;++k)node.box.add(tris[perm[k]].box);
            }else{
                node.region=commonChildren(node);
                node.box.add(tree[node.a].box);node.box.add(tree[node.b].box);
            }
            cost+=node.box.area();
        }
        return cost;
    }
    void run(int count,const double* xyz,const Face* faces,const int* weld,bool reuse){
        total=0;out.clear();visits=0;tests=0;builds=0;refits=0;
        if(reduced())limits.assign(regions,radius2);
        buildNs=refitNs=0;
        static_assert(sizeof(Face)==3*sizeof(int32_t),"face ABI");
        tris.resize(count);tree.reserve(count);
        for(int k=0;k<count;k++){
            Tri& t=tris[k];t.box=Box{};
            for(int j=0;j<3;j++){
                int v=faces[k].i[j],p=3*v;
                t.weld[j]=weld[v];
                t.p[j]=V{xyz[p],xyz[p+1],xyz[p+2]};t.box.add(t.p[j]);
            }
            t.n=(t.p[1]-t.p[0]).cross(t.p[2]-t.p[0]).unit();
        }
        bool rebuild=!reuse || tree.empty() || topology.size()!=size_t(count)
                    || memcmp(topology.data(),faces,count*sizeof(Face))!=0;
        if(!rebuild){
            auto start=chrono::steady_clock::now();
            ++refits;
            rebuild=refit()>1.45*builtArea;
            refitNs=chrono::duration_cast<chrono::nanoseconds>(chrono::steady_clock::now()-start).count();
        }
        if(rebuild){
            auto start=chrono::steady_clock::now();
            tree.clear();topology.clear();
            perm.resize(count);iota(perm.begin(),perm.end(),0);
            build(0,count);
            builtArea=0.;
            for(const auto& node:tree)builtArea+=node.box.area();
            topology.assign(faces,faces+count);
            ++builds;
            buildNs=chrono::duration_cast<chrono::nanoseconds>(chrono::steady_clock::now()-start).count();
        }
        visit(0,0);
        // Traversal order must not break ties or change reduction order.
        if(total<=capacity)sort(out.begin(),out.end(),[](const Record& a,const Record& b){
            return a.i==b.i ? a.j<b.j : a.i<b.i;
        });
    }
};

#ifdef _WIN32
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C" __attribute__((visibility("default")))
#endif
API int cc_version(){return 5;}
static int findPairs(
    int nv,int nf,int ne,int nr,double radius,const double* xyz,const Face* faces,
    const int* weld,const int* ind,const int* edges,const int* part,const uint8_t* policy,
    Record* rec,int capacity,int reuse,uint64_t* stats,const Record** view,
    const int64_t* cuts,int cutCount,const int64_t* nearKeys,int nearCount){
    if(nv<=0 || nv>100000000 || nf<=0 || nf>100000000 || nr<=0 || nr>4096 ||
       ne<0 || capacity<=0 || !isfinite(radius)||radius<=0 || !xyz || !faces ||
       !weld || !ind || !part || !policy || (!rec&&!view) || (!edges&&ne) ||
       cutCount < -1 || nearCount<0 || (cutCount>0 && !cuts) || (nearCount && !nearKeys))return -1;
    try {
        if(ind[0]!=0 || ind[nv]!=ne)return -2;
        for(int v=0;v<nv;v++){
            if(weld[v]<0||weld[v]>=nv || ind[v]<0 || ind[v+1]<ind[v] || ind[v+1]>ne)return -2;
            for(int j=0;j<3;j++)if(!isfinite(xyz[3*v+j]))return -3;
        }
        for(int i=0;i<ne;i++)if(edges[i]<0||edges[i]>=nv)return -2;
        for(int i=0;i<nf;i++){
            if(part[i]<0||part[i]>=nr)return -2;
            for(int j=0;j<3;j++)if(faces[i].i[j]<0||faces[i].i[j]>=nv)return -2;
        }
        static thread_local Tree cached;
        Tree single;
        Tree& t=(reuse||view)?cached:single;
        t.ind=ind;t.edges=edges;t.part=part;t.policy=policy;t.regions=nr;t.capacity=capacity;
        t.baseCuts=cuts;t.cutCount=cutCount;t.baseNear=nearKeys;t.nearCount=nearCount;
        t.radius2=radius*radius;
        t.run(nf,xyz,faces,weld,reuse!=0);
        if(stats){
            stats[0]=t.builds;stats[1]=t.refits;
            stats[2]=t.visits;stats[3]=t.tests;
            stats[4]=t.buildNs;stats[5]=t.refitNs;
        }
        if(view)*view=t.out.data();
        else if(t.total<=capacity)copy(t.out.begin(),t.out.end(),rec);
        return t.total;
    }catch(...){return -4;}
}

// The original ABI remains available for callers with a fixed result buffer.
API int cc_pairs(
    int nv,int nf,int ne,int nr,double radius,const double* xyz,const Face* faces,
    const int* weld,const int* ind,const int* edges,const int* part,const uint8_t* policy,
    Record* rec,int capacity,int reuse,uint64_t* stats){
    return findPairs(nv,nf,ne,nr,radius,xyz,faces,weld,ind,edges,part,policy,
                     rec,capacity,reuse,stats,nullptr,nullptr,-1,nullptr,0);
}

// A single traversal produces a complete thread-local result. The caller
// copies the records before making another query on the same thread.
API int cc_pairs_view(
    int nv,int nf,int ne,int nr,double radius,const double* xyz,const Face* faces,
    const int* weld,const int* ind,const int* edges,const int* part,const uint8_t* policy,
    const Record** view,int reuse,uint64_t* stats,const int64_t* cuts,int cutCount,
    const int64_t* nearKeys,int nearCount){
    if(!view)return -1;
    *view=nullptr;
    return findPairs(nv,nf,ne,nr,radius,xyz,faces,weld,ind,edges,part,policy,
                     nullptr,numeric_limits<int>::max(),reuse,stats,view,cuts,cutCount,nearKeys,nearCount);
}
