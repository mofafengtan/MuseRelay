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

// Columns: center, half width, mark A/B, stretch A/B and phase blend.
API int mr_grains(const double* q,int count,const double* rows,int pulses,
                  double* y,int frames,double* w,const double* window_table,const int* offsets){
    if(!q||!rows||!y||!w||count<2||pulses<1||frames<1||frames>44100*65)return 1;
    memset(y,0,sizeof(double)*frames);
    memset(w,0,sizeof(double)*frames);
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
        for(int i=a;i<=b;i++){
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
