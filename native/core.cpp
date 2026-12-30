// MuseRelay DSP ABI 1. No global state or third-party runtime.
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#ifdef _WIN32
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C" __attribute__((visibility("default")))
#endif

static double interp(const double* q,int count,double at){
    if(at<=0)return q[0];
    if(at>=count-1)return q[count-1];
    int i=int(at);
    return q[i]+(q[i+1]-q[i])*(at-i);
}
API int mr_version(){return 1;}

#ifdef MR_DLL
// Optional ABI 1 extension. Query size first, then fill a single phase buffer.
// Preserve NumPy's cosine backend: even a one-ulp change can alter the wet mix.
API int mr_phases(const double* rows,int pulses,int frames,int* offsets,double* phase,int capacity){
    if(!rows||!offsets||pulses<1||frames<1||frames>44100*65)return -1;
    int total=0;
    for(int p=0;p<pulses;p++){
        const double* r=rows+size_t(p)*7;
        double c=r[0],w=r[1];
        if(!isfinite(c)||fabs(c)>1e8||!(w>0&&w<=100000))return -2;
        int a=(int)ceil(c-w),b=(int)floor(c+w);
        if(a<0)a=0;
        if(b>=frames)b=frames-1;
        offsets[p]=total;
        if(b<a)continue;
        int next=total+(b-a+1);
        if(next>32*frames+100000||(phase&&next>capacity))return -3;
        if(phase)for(int i=a;i<=b;i++){
            double u=(i-c)/w;
            phase[total+i-a]=3.141592653589793*(u<-1?-1:u>1?1:u);
        }
        total=next;
    }
    return total;
}
API void mr_hann(double* v,int n){
    for(int i=0;i<n;i++)v[i]=.5+.5*v[i];
}
#endif

#if defined(MR_DLL) && defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__)) && !defined(_MSC_VER)
#include <immintrin.h>
#define MR_SIMD __attribute__((target("avx2")))
#include <cpuid.h>
__attribute__((target("xsave"))) static bool has_ymm(){return (_xgetbv(0)&6)==6;}
API int mr_avx2(){
    unsigned a,b,c,d;
    if(!__get_cpuid(1,&a,&b,&c,&d) || !(c&bit_OSXSAVE) || !(c&bit_AVX) || !has_ymm())return 0;
    return __get_cpuid_count(7,0,&a,&b,&c,&d) && (b&bit_AVX2);
}

MR_SIMD static inline __m256d lookup4(const double* q,int count,__m256d pos){
    auto end=_mm256_set1_pd(count-1);
    auto x=_mm256_min_pd(end,_mm256_max_pd(_mm256_setzero_pd(),pos));
    auto j=_mm256_cvttpd_epi32(x);
    auto k=_mm_min_epi32(_mm_add_epi32(j,_mm_set1_epi32(1)),_mm_set1_epi32(count-1));
    auto lo=_mm256_i32gather_pd(q,j,8),hi=_mm256_i32gather_pd(q,k,8);
    auto v=lo+(hi-lo)*(x-_mm256_cvtepi32_pd(j));
    return _mm256_blendv_pd(v,lo,_mm256_or_pd(_mm256_cmp_pd(x,end,_CMP_EQ_OQ),
                                               _mm256_cmp_pd(x,_mm256_setzero_pd(),_CMP_EQ_OQ)));
}

// Vector lanes cover separate frames. Accumulate pulses in their original order.
MR_SIMD static int mix4(const double* q,int count,const double* r,double* y,double* w,
                        const double* win,int a,int b){
    int i=a;
    auto blend=_mm256_set1_pd(r[6]),inv=_mm256_set1_pd(1-r[6]);
    for(;i+3<=b;i+=4){
        auto off=_mm256_setr_pd(i,i+1,i+2,i+3)-_mm256_set1_pd(r[0]);
        auto l=lookup4(q,count,_mm256_set1_pd(r[2])+off*_mm256_set1_pd(r[4]));
        auto h=lookup4(q,count,_mm256_set1_pd(r[3])+off*_mm256_set1_pd(r[5]));
        auto v=_mm256_loadu_pd(win+(i-a));
        _mm256_storeu_pd(y+i,_mm256_loadu_pd(y+i)+v*(inv*l+blend*h));
        _mm256_storeu_pd(w+i,_mm256_loadu_pd(w+i)+v);
    }
    return i;
}
#endif

// Columns: center, half width, mark A/B, stretch A/B and phase blend.
API int mr_grains(const double* q,int count,const double* rows,int pulses,
                  double* y,int frames,double* w,const double* window_table,const int* offsets){
    if(!q||!rows||!y||!w||count<2||pulses<1||frames<1||frames>44100*65)return 1;
    memset(y,0,sizeof(double)*frames);
    memset(w,0,sizeof(double)*frames);
#ifdef MR_SIMD
    bool simd=window_table && mr_avx2();
#endif
    int64_t work=0;
    for(int p=0;p<pulses;p++){
        const double* r=rows+p*7;
        for(int j=0;j<7;j++)if(!isfinite(r[j])||fabs(r[j])>1e8)return 2;
        double center=r[0],width=r[1];
        if(width<=0||width>100000)return 3;
        int a=(int)ceil(center-width),b=(int)floor(center+width);
        if(a<0)a=0;
        if(b>=frames)b=frames-1;
        if(b<a)continue;
        work+=b-a+1;
        if(work>frames*32LL+100000)return 4;
        int i=a;
#ifdef MR_SIMD
        if(simd)i=mix4(q,count,r,y,w,window_table+offsets[p],a,b);
#endif
        for(;i<=b;i++){
            double off=i-center;
            double window=window_table ? window_table[offsets[p]+i-a] : .5+.5*cos(3.141592653589793*(off/width));
            double l=interp(q,count,r[2]+off*r[4]);
            double h=interp(q,count,r[3]+off*r[5]);
            y[i]+=window*((1-r[6])*l+r[6]*h);
            w[i]+=window;
        }
    }
    for(int i=0;i<frames;i++)y[i]/=w[i]>.45?w[i]:.45;
    return 0;
}
#ifndef MR_DLL
#include "player.hpp"
#endif
