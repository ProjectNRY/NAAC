// SPDX-License-Identifier: LicenseRef-NGPL-3.0
// Independent software raster for one panel of a sampled motion.
// Projection and overlays always use the same two sets of sampled vertices.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>
using namespace std;
namespace {
struct V {
    double x=0,y=0,z=0;
    V operator-(V a)const {return {x-a.x,y-a.y,z-a.z};}
    V cross(V b)const{return {y*b.z-z*b.y,z*b.x-x*b.z,x*b.y-y*b.x};}
    double dot(V b)const{return x*b.x+y*b.y+z*b.z;}
    V unit()const{double l=sqrt(max(1e-16,dot(*this)));return {x/l,y/l,z/l};}
    void add(V q){x+=q.x;y+=q.y;z+=q.z;}
};
double cross(V a,V b,V c){
    return (b.x-a.x)*(c.z-a.z)-(b.z-a.z)*(c.x-a.x);
}
}
#ifdef _WIN32
#define EXPORT extern "C" __declspec(dllexport)
#else
#define EXPORT extern "C" __attribute__((visibility("default")))
#endif
EXPORT int cc_preview(int w,int h,int nv,int nf,const V* p,const int32_t* f,uint8_t* rgb){
    if(!p||!f||!rgb||w<1||h<1||w>8192||h>8192||nv<1||nf<1||nv>10000000||nf>20000000)return -1;
    try {
        // A worker visits many frames. Retain its allocations but never share
        // a depth buffer or normal accumulators between simultaneous draws.
        thread_local vector<V> normal;
        thread_local vector<double> values,depth;
        normal.assign(nv,V{});
        values.resize(nv);
        depth.assign(size_t(w)*h,1.e20);
        for(int j=0;j<nv;j++)
            if(!isfinite(p[j].x)||!isfinite(p[j].y)||!isfinite(p[j].z)||
               abs(p[j].x)>1.e6||abs(p[j].z)>1.e6)return -2;
        for(int i=0;i<nf;++i){
            int a=f[i*3],b=f[i*3+1],c=f[i*3+2];
            if(min({a,b,c})<0||max({a,b,c})>=nv)return -3;
            // Projection flips the vertical axis to image rows. Restore the
            // outward normal so a front-facing surface receives the key light.
            V n=(p[c]-p[a]).cross(p[b]-p[a]).unit();
            normal[a].add(n);normal[b].add(n);normal[c].add(n);
        }
        V key=V{-.47,-.72,-.56}.unit();
        for(int j=0;j<nv;j++){
            V v=normal[j].unit();
            if(v.y>0.)v={-v.x,-v.y,-v.z};
            values[j]=clamp(.54+.43*v.dot(key)+.085*(1.-abs(v.y)),.30,1.);
        }
        for(int i=0;i<nf;++i){
            int j=f[i*3],k=f[i*3+1],l=f[i*3+2];
            V a=p[j],b=p[k],c=p[l];
            double div=cross(a,b,c);
            if(abs(div)<1.e-9)continue;
            int x0=max(0,int(ceil(min({a.x,b.x,c.x})-.500001))),x1=min(w-1,int(floor(max({a.x,b.x,c.x})-.499999)));
            int y0=max(0,int(ceil(min({a.z,b.z,c.z})-.500001))),y1=min(h-1,int(floor(max({a.z,b.z,c.z})-.499999)));
            if(x0>x1||y0>y1)continue;
            // Barycentric coordinates vary linearly across each scanline.
            double inv=1./div,dxu=(b.z-c.z)*inv,dxv=(c.z-a.z)*inv;
            for(int y=y0;y<=y1;++y){
              V s={x0+.5,0.,y+.5};
              double u=cross(b,c,s)*inv,v=cross(c,a,s)*inv;
              for(int x=x0;x<=x1;++x,u+=dxu,v+=dxv){
                double r=1.-u-v;
                if(min({u,v,r})< -1.e-6) continue;
                int at=y*w+x;
                double z=u*a.y+v*b.y+r*c.y;
                if(z>=depth[at])continue;
                depth[at]=z;
                double shade=u*values[j]+v*values[k]+r*values[l];
                rgb[3*at]=uint8_t(216*shade);
                rgb[3*at+1]=uint8_t(229*shade);
                rgb[3*at+2]=uint8_t(244*shade);
              }
            }
        }
        return 0;
    }catch(...){return -4;}
}
