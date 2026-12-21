// MuseRelay native style measurements. No third-party runtime.
// stdin: tempo, count, events (seconds, MIDI, seconds, gain, turns, bend span).
// Optional tail: mono f32le at 24000 Hz after a single LF.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <memory>
#ifdef _WIN32
#include <io.h>
#include <fcntl.h>
#endif
using namespace std;
struct Note {double t,p,d,g,r,c;};
struct Features {
    double v[16]{};
    size_t n;
    explicit Features(size_t count):n(count){if(n>16)std::abort();}
    double* begin(){return v;}
    double* end(){return v+n;}
    size_t size()const{return n;}
    double& operator[](size_t i){return v[i];}
    double operator[](size_t i)const{return v[i];}
};
static double clip(double v){return clamp(v,0.,1.);}
static void emit(const Features& a){
    putchar('[');
    for(size_t i=0;i<a.size();i++)printf("%s%.8g",i?",":"",a[i]);
    putchar(']');
}
static int profile(){
    int n;
    double bpm;
    if(scanf("%lf%d",&bpm,&n)!=2||n<0||n>100000||!(bpm>0&&bpm<=600))return 2;
    unique_ptr<Note[],decltype(&free)> a(static_cast<Note*>(calloc(n,sizeof(Note))),free);
    if(n&&!a)return 2;
    double end=0;
    for(int i=0;i<n;i++){
        Note& e=a[i];
        if(scanf("%lf%lf%lf%lf%lf%lf",&e.t,&e.p,&e.d,&e.g,&e.r,&e.c)!=6)return 2;
        if(!(e.t>=0&&e.t<3600&&e.p>=0&&e.p<=127&&e.d>0&&e.d<601&&e.g>=0&&e.g<=10&&e.c>=0&&e.c<20000&&e.r>=0&&e.r<10000))return 2;
        end=max(end,e.t+e.d);
    }
    if(getchar()!=10)return 2;
    Features melody(12),rhythm(10),form(16),vocal(6),contour(16),count(8),movement(9);
    if(n){
        double beat=60/bpm;
        for(int i=0;i<n;i++){
            Note e=a[i];
            double delta=i?e.p-a[i-1].p:0;
            int interval=int(min(7.,abs(delta)));
            if(i){
                melody[interval]+=1./max(1,n-1);
                melody[8]+=(delta>0)/double(n-1);
                melody[9]+=(delta<0)/double(n-1);
            }
            melody[10]+=e.p/(127*n);
            melody[11]+=e.d*e.p/(127*end);
            double b=e.t/beat;
            rhythm[(int)round(b*4)%4]+=1./n;
            rhythm[4]+=min(e.d/beat,4.)/(4*n);
            rhythm[5]+=(e.d<beat*.48)/double(n);
            rhythm[6]+=(e.d>beat*1.4)/double(n);
            rhythm[7]+=clip((e.t-(i?a[i-1].t+a[i-1].d:0))/beat)/n;
            rhythm[8]=clip(n*beat/end/6);
            rhythm[9]=clip(bpm/240);
            int j=min(7,int(e.t/end*8));
            count[j]++;
            contour[j]+=e.g;
            contour[j+8]+=e.p;
            if(i>=2){
                int prev=(a[i-1].p>a[i-2].p)-(a[i-1].p<a[i-2].p);
                int dir=(delta>0)-(delta<0);
                movement[(prev+1)*3+dir+1]+=1./(n-2);
            }
            form[j]+=1./n;
            form[8+j]+=e.d*8/end;
            vocal[0]+=clip(e.r)/n;
            vocal[1]+=clip(e.c/200)/n;
            vocal[2]+=clip(e.g/2)/n;
            vocal[3]+=clip(e.g*e.g/4)/n;
            if(i+1<n){
                double next=a[i+1].t-e.t;
                if(!(next>0))return 2;
                vocal[4]+=clip(e.d/next)/max(1,n-1);
                vocal[5]+=(next-e.d>.18)/double(max(1,n-1));
            }
        }
        for(double& x:form)x=clip(x);
        for(int j=0;j<8;j++){
            contour[j]=count[j]?clip(.5*contour[j]/count[j]/max(.001,2*vocal[2])):.5;
            contour[j+8]=count[j]?clip(.5+(contour[j+8]/count[j]-127*melody[10])/24):.5;
        }
    }
    Features timbre(8);
    float buf[1200];
    double peak=0;
    size_t frames=0,active=0,len;
    while((len=fread(buf,sizeof(float),1200,stdin))>0){
        if(++frames>72000)return 2;
        double power=0,diff=0,cross=0;
        for(size_t i=0;i<len;i++){
            double v=buf[i];
            if(!isfinite(v)||abs(v)>256)return 2;
            power+=v*v;
            peak=max(peak,abs(v));
            if(i){
                double d=v-buf[i-1];diff+=d*d;
                cross+=(v*buf[i-1]<0);
            }
        }
        if(power/len<1.e-7)continue;
        active++;
        timbre[0]+=clip(sqrt(diff/power)/2);
        timbre[1]+=cross/len;
        timbre[2]+=clip((70+10*log10(power/len))/70);
        double bands[5]={},sum=0;
        // Five coarse spectral regions from a dyadic Haar decomposition.
        for(size_t stride=1,j=0;j<5;j++,stride*=2){
            for(size_t i=0;i+stride<len;i+=2*stride){
                double l=buf[i],r=buf[i+stride];
                bands[j]+=(l-r)*(l-r)*.5;
                buf[i]=float((l+r)*.7071067811865476);
            }
            sum+=bands[j];
        }
        for(int j=0;j<5;j++)timbre[3+j]+=bands[j]/max(1.e-15,sum);
    }
    if(!n&&!active)return 2;
    printf("{");
    if(n){
        printf("\"melody\":");emit(melody);
        printf(",\"rhythm\":");emit(rhythm);
        printf(",\"structure\":");emit(form);
        printf(",\"phrasing\":");emit(vocal);printf(",\"contour\":");emit(contour);printf(",\"movement\":");emit(movement);
    }
    if(active){
        for(double& v:timbre)v/=active;
        printf("%s\"timbre\":",n?",":"");emit(timbre);
    }
    puts("}");return 0;
}
#include <cstring>
#include "ensemble.hpp"
int main(int argc,char** argv){
#ifdef _WIN32
    _setmode(_fileno(stdin),_O_BINARY);
#endif
    if(argc==2&&!strcmp(argv[1],"--ensemble"))return ensemble();
    return profile();
}
