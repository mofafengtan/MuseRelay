// Portable MRP1 reader and dry-vocal renderer. Little endian, IEEE floats.
#include <vector>
#include <algorithm>
#include <stdexcept>
#ifdef _WIN32
#include <wchar.h>
#include <io.h>
#include <fcntl.h>
#include <sys/stat.h>
using PathChar=wchar_t;
static FILE* create(const wchar_t* p){
    int fd=_wopen(p,_O_WRONLY|_O_CREAT|_O_EXCL|_O_BINARY,_S_IREAD|_S_IWRITE);
    return fd<0?nullptr:_fdopen(fd,"wb");
}
#else
using PathChar=char;
static FILE* create(const char* p){return fopen(p,"wbx");}
#endif
using Vec=std::vector<double>;
constexpr int SR=44100;
static void check(bool ok){if(!ok)throw std::runtime_error("Invalid MRP1 or file I/O error");}
struct Reader{
    FILE* f;
    ~Reader(){if(f)fclose(f);}
    template<class T>T get(){T x;check(fread(&x,sizeof(T),1,f)==1);return x;}
    int integer(int low,int high){int x=get<int32_t>();check(x>=low&&x<=high);return x;}
    Vec data(size_t n){
        Vec v(n);
        if(n)check(fread(v.data(),8,n,f)==n);
        for(double d:v)check(isfinite(d));
        return v;
    }
};
static double deviation(const double* x,int n){
    double avg=0,var=0;
    for(int i=0;i<n;i++)avg+=x[i];
    avg/=n;
    for(int i=0;i<n;i++)var+=(x[i]-avg)*(x[i]-avg);
    return sqrt(var/n);
}
static void filter(Vec& y,const Vec& sos){
    int n=int(y.size()),pad=15;
    Vec z(n+2*pad);
    std::copy(y.begin(),y.end(),z.begin()+pad);
    for(int i=1;i<=pad;i++){
        z[pad-i]=2*y.front()-y[i];
        z[n+pad-1+i]=2*y.back()-y[n-1-i];
    }
    for(int pass=0;pass<2;pass++){
        double init=z[0];
        for(int j=0;j<16;j+=8){
            const double* p=sos.data()+j;
            double a=p[6]*init,b=p[7]*init;
            for(double& x:z){
                double t=p[0]*x+a;
                a=(p[1]*x-p[4]*t)+b;
                b=p[2]*x-p[5]*t;
                x=t;
            }
        }
        std::reverse(z.begin(),z.end());
    }
    std::copy_n(z.begin()+pad,n,y.begin());
}
static double ramp(double x){return std::clamp(x,0.,1.);}
static double curve(double t,const Vec& pts){
    size_t j=0;
    while(j+2<pts.size()&&pts[j+2]<=t)j+=2;
    if(t<=pts[j]||j+2>=pts.size())return pts[j+1];
    return pts[j+1]+(pts[j+3]-pts[j+1])/(pts[j+2]-pts[j])*(t-pts[j]);
}
static void write_output(const std::vector<float>&,int,const PathChar*);
static void render(Reader& r,const PathChar* path){
    check(r.get<uint32_t>()==0x3150524d&&r.get<int>()==SR);
    int total=r.integer(1,601*SR),count=r.integer(1,50000);
    std::vector<float> out(total);
    std::vector<Vec> sources;
    int64_t storage=0,budget=0;
    const Vec basic={0,1,.2,1,.75,.953,1,.84},boost={0,1.35,.14,1.26,.36,1,1,.98};
    Vec sustained={0,.64,.095,1.02,.28,.91,.65,1,.83,.91,1,.51};
    const double pi=3.141592653589793;
    for(int note=0;note<count;note++){
        int id=r.integer(0,(int)sources.size()),samples=r.integer(0,SR*60);
        int pulses=r.integer(1,1000000),n=r.integer(100,SR*65);
        int attack=r.integer(0,n/2),ahead=r.integer(0,attack);
        int pos=r.integer(-ahead,total-1),flags=r.integer(0,31);
        double gain=r.get<double>();
        budget+=n;storage+=samples;
        check(budget<SR*1800LL&&storage<SR*600LL&&pos+n<=total&&gain>0&&gain<=1);
        if(samples){check(id==(int)sources.size());sources.push_back(r.data(samples));}
        check(id<(int)sources.size());
        auto& src=sources[id];
        Vec rows=r.data(7*pulses),con=r.data(attack),y(n),w(n);
        double breath_sd=(flags&2)?r.get<double>():0;
        Vec sos=r.data(16);
        check(!mr_grains(src.data(),(int)src.size(),rows.data(),pulses,y.data(),n,w.data(),nullptr,nullptr));
        if(attack){
            double alpha=1;
            if(flags&3){
                double ratio=deviation(y.data()+attack,n-attack)/std::max(1e-5,(flags&2)?breath_sd:deviation(con.data(),attack));
                alpha=(flags&2)?std::min(2.,.34*ratio):std::min(1.06,.60*ratio);
            }
            int fade=std::min(176,attack);
            for(int i=0;i<attack;i++)
                y[i]+=(.5+.5*cos(pi*ramp(double(i-attack+fade)/fade)))*(con[i]*alpha-y[i]);
        }
        filter(y,sos);
        double energy=0;
        for(int i=0;i<n;i++){
            double u=double(i-attack)/(n-attack);
            double a=sin(pi/2*ramp(i/(.0038*SR))),b=sin(pi/2*ramp((n-1-i)/std::min(.028*SR,n*.16)));
            y[i]*=a*a;y[i]*=b*b;y[i]*=curve(u,basic);
            if(flags&4)y[i]*=curve(u,sustained);
            if(flags&8)y[i]*=curve(u,boost);
            energy+=y[i]*y[i];
        }
        double norm=std::max(.0001,sqrt(energy/(n-ahead)));
        for(double& x:y)x/=norm;
        if(flags&16){
            Vec bp=y;
            filter(bp,r.data(16));
            double amount=r.get<double>();
            for(int i=0;i<n;i++)y[i]+=amount*bp[i];
        }
        Vec points=r.data(2*r.integer(0,100000));
        size_t j=0;
        for(int i=std::max(0,-pos);i<n;i++){
            if(!points.empty()){
                double ms=double(i-ahead)/SR*1000;
                while(j+2<points.size()&&points[j+2]<=ms)j+=2;
                double db=points[j+1];
                if(j+2<points.size()&&ms>points[j])
                    db+=(points[j+3]-db)/(points[j+2]-points[j])*(ms-points[j]);
                y[i]*=pow(10.,db/20);
            }
            if(pos<0&&i+pos<60)y[i]*=double(i+pos)/59;
            out[i+pos]=float(out[i+pos]+y[i]*gain);
            check(isfinite(out[i+pos]));
        }
    }
    check(fgetc(r.f)==EOF);
    write_output(out,count,path);
}
static void write_output(const std::vector<float>& out,int count,const PathChar* path){
    int total=int(out.size());
    float peak=0;
    for(float v:out)peak=std::max(peak,fabsf(v));
    float gain=peak>.92f?.92f/peak:1.f;
    FILE* f=create(path);
    if(!f)throw std::runtime_error("Cannot create output (already exists or inaccessible)");
    uint32_t sz=total*6,header[]={0x46464952,36+sz,0x45564157,0x20746d66,16,0x20001,44100,264600,0x180006,0x61746164,sz};
    check(fwrite(header,1,44,f)==44);
    unsigned char bytes[6*4096];
    for(int start=0;start<total;start+=4096){
        int block=std::min(4096,total-start);
        for(int i=0;i<block;i++){
            uint32_t v=uint32_t(int32_t(nearbyint(double(out[start+i]*gain)*2147483648.)));
            for(int j=0;j<3;j++)bytes[6*i+j]=bytes[6*i+j+3]=(v>>(8*(1+j)))&255;
        }
        check(fwrite(bytes,6,block,f)==size_t(block));
    }
    check(!fclose(f));
    printf("{\"notes\":%d,\"frames\":%d,\"rate\":44100,\"bits\":24}\n",count,total);
}
#include "sample.hpp"
#ifdef _WIN32
int wmain(int argc,wchar_t** argv){
#else
int main(int argc,char** argv){
#endif
    try{
#ifdef _WIN32
        bool raw=argc>=5&&!wcscmp(argv[1],L"--sing");
#else
        bool raw=argc>=5&&!strcmp(argv[1],"--sing");
#endif
        if(raw){sing(argc,argv);return 0;}
        if(argc!=3){fprintf(stderr,"muserelay INPUT.mrp NEW.wav or --sing notes.tsv NEW.wav sample1.wav ...\n");return 2;}
        Reader r{open_input(argv[1])};
        check(r.f!=nullptr);render(r,argv[2]);return 0;
    }catch(const std::exception& e){fprintf(stderr,"%s\n",e.what());return 1;}
}
