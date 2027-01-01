// SPDX-License-Identifier: LicenseRef-NGPL-3.0
// Convex support-plane queries used only to propose motion edits.
// Acceptance and all reported intersections use the original, unpartitioned mesh.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <future>
#include <thread>
#include <vector>
using namespace std;
#ifdef _WIN32
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C" __attribute__((visibility("default")))
#endif
namespace {
struct V {
    double x,y,z;
    double dot(V b)const{return x*b.x+y*b.y+z*b.z;}
    V operator-(V b)const{return {x-b.x,y-b.y,z-b.z};}
    V operator+(V b)const{return {x+b.x,y+b.y,z+b.z};}
    V operator*(double k)const{return {k*x,k*y,k*z};}
    V cross(V b)const{return {y*b.z-z*b.y,z*b.x-x*b.z,x*b.y-y*b.x};}
    double len2()const{return dot(*this);}
    V unit()const{return (*this)*(1./sqrt(max(1e-32,len2())));}
};
struct Group {
    V low={1e20,1e20,1e20},high={-1e20,-1e20,-1e20},center={};
    int i=0,j=0;
    void set(const V *p,int start,int stop){
        i=start;j=stop;
        for(int k=i;k<j;++k){
            V v=p[k];center=center+v;
            low={min(low.x,v.x),min(low.y,v.y),min(low.z,v.z)};
            high={max(high.x,v.x),max(high.y,v.y),max(high.z,v.z)};
        }
        center=center*(1./(stop-start));
    }
    double bound(const Group& b)const{
        V u=low-b.high,v=b.low-high;
        return max({u.x,u.y,u.z,v.x,v.y,v.z});
    }
};
struct Contact{
    double gap=-1e30;
    V axis={},pt={},qt={};
};
struct Query {
    const V *p;
    Group a,b;
    V pref;
    double bias,stop;
    Contact hit;
    double score=-1e30;
    bool axis(V n){
        double bonus=bias*n.dot(pref);
        double la=1e99,hb=-1e99;
        for(int i=a.i;i<a.j;++i)la=min(la,n.dot(p[i]));
        double at=la+bonus-score;
        for(int i=b.i;i<b.j;++i){
            hb=max(hb,n.dot(p[i]));
            if(hb>at)return false;
        }
        double gap=la-hb;
        if(gap+bonus>score){score=gap+bonus;hit.gap=gap;hit.axis=n;}
        return gap>stop;
    }
    Contact run(const vector<V>& dirs,V seed={}) {
        if(a.bound(b)>stop)return {};
        if(seed.len2()>.5 && axis(seed))return {};
        V dc=a.center-b.center;
        if(dc.len2()>1.e-12 && axis(dc.unit()))return {};
        if(pref.len2()>.5 && axis(pref))return {};
        for(V n:dirs)if(axis(n))return {};
        for(double step:{.18,.082,.036,.016,.007,.003}){
            V n=hit.axis, t=n.cross(abs(n.z)<.8?V{0,0,1}:V{1,0,0}).unit(),u=n.cross(t);
            for(int i=0;i<8;++i){
                double h=i*0.7853981633974483;
                if(axis((n+(t*cos(h)+u*sin(h))*step).unit()))return {};
            }
        }
        V n=hit.axis;
        auto contact=[&](const Group& g,V dir){
            double l=1e99, w=0;V acc={};
            for(int i=g.i;i<g.j;++i)l=min(l,p[i].dot(dir));
            for(int i=g.i;i<g.j;++i){
                double v=max(0.,1.-(p[i].dot(dir)-l)/.8);
                acc=acc+p[i]*(v*v); w+=v*v;
            }
            return acc*(1./max(w,1.e-12));
        };
        hit.pt=contact(a,n);hit.qt=contact(b,n*(-1));
        return hit;
    }
};
}
static_assert(sizeof(Contact)==10*sizeof(double),"ABI");

API int cc_support(int nf,int nv,int ng,int np,int nr,double radius,double memory,const V *x,
                   const int32_t *bounds,const int32_t *pairs,const int32_t *mapping,
                   const V *tracks,Contact *out) {
    if(nf<=0||nv<=0||ng<=0||np<=0||!x||!bounds||!pairs||!out||radius<=0||memory<0)return -1;
    if(nr<0||(nr&&(!mapping||!tracks)))return -5;
    if(nr)for(int j=0;j<np;++j)if(mapping[j]<-nr||mapping[j]>nr)return -5;
    if(bounds[0]!=0||bounds[ng]!=nv)return -2;
    for(int i=0;i<ng;i++)if(bounds[i+1]<=bounds[i])return -2;
    for(int i=0;i<2*np;i++)if(pairs[i]<0||pairs[i]>=ng)return -3;
    try{
        vector<Group> groups(size_t(nf)*ng);
        vector<V> dirs;
        for(int k=0;k<104;k++){
            double z=(2*k+1)/104.-1,r=sqrt(1-z*z),a=2.399963229728653*k;
            dirs.push_back({r*cos(a),r*sin(a),z});
        }
        for(int t=0;t<nf;t++){
            auto p=x+size_t(t)*nv;
            auto g=groups.data()+size_t(t)*ng;
            for(int j=0;j<ng;++j)g[j].set(p,bounds[j],bounds[j+1]);
        }
        // History couples successive frames of one link, never two links.
        // Interleave links so heavy shoulder and palm queries are distributed
        // across workers without splitting a trajectory or changing its order.
        const int lanes=size_t(nf)*np<1024?1:min({6,np,max(1,int(thread::hardware_concurrency())-1)});
        auto run=[&](int lane){
          vector<V> pref((np+lanes-1)/lanes);
          for(int t=0;t<nf;t++){
            const auto p=x+size_t(t)*nv;
            const auto g=groups.data()+size_t(t)*ng;
            for(int j=lane;j<np;j+=lanes){
                Query q{p,g[pairs[j*2]],g[pairs[j*2+1]],pref[j/lanes],memory,radius};
                Contact h=q.run(dirs);
                // Keep the geometric history independent of the source. Never
                // attract a clear neighbour, or use a biased score as a gap.
                pref[j/lanes]=h.axis;
                int code=nr?mapping[j]:0;
                if(code && h.gap<0. && h.gap>-1.e4){
                    V hint=tracks[size_t(abs(code)-1)*nf+t]*(code<0?-1.:1.);
                    double magnitude=sqrt(hint.len2());
                    if(magnitude>.5 && h.axis.dot(hint)<.95*magnitude){
                        // A shallow contact has a small budget for taking a
                        // longer way out. A deep one can choose the other side.
                        double limit=min(magnitude,2.-.8*h.gap);
                        V bias=hint*(limit/magnitude)+q.pref*memory;
                        double weight=sqrt(bias.len2());
                        if(weight>.5){
                            Query guided{p,q.a,q.b,bias.unit(),weight,radius};
                            Contact alternate=guided.run(dirs,h.axis);
                            if(alternate.gap>-1.e4)h=alternate;
                        }
                    }
                }
                out[size_t(t)*np+j]=h;
            }
          }
        };
        vector<future<void>> jobs;
        for(int i=1;i<lanes;++i)jobs.emplace_back(async(launch::async,run,i));
        run(0);
        for(auto& job:jobs)job.get();
        return 0;
    }catch(...){return -4;}
}

// Lower symmetric band matrix B[j * width + i - j] = H(i,j), i >= j.
// In-place LDL^T solve for temporally coupled pose proposals. Blender ships
// NumPy but not SciPy. Keep the modifications outside Blender's main process.
API int cc_band(int n,int width,double *B,double *x){
    if (!B || !x || n<1 || width<1 || width>n || width>4096) return -1;
    for (int j=0;j<n;++j) {
        double *col=B+size_t(j)*width;
        double d=col[0];
        if (!(d>1.e-14) || !isfinite(d)) return -2;
        int m=min(n-j,width);
        for (int k=1;k<m;++k) {
            double s=col[k]/d;
            if (s!=0.) {
                double *dst=col+size_t(k)*width;
                for (int l=k;l<m;++l) dst[l-k]-=s*col[l];
                x[j+k]-=s*x[j];
                col[k]=s;
            }
        }
        x[j]/=d;
    }
    for(int j=n-1;j>=0;--j) {
        const double *col=B+size_t(j)*width;
        for(int k=1;k<min(n-j,width);++k) x[j]-=col[k]*x[j+k];
        if(!isfinite(x[j])) return -3;
    }
    return 0;
}
