// Standalone single-syllable WAV input. No host or model required.
struct Sample {
    Vec x;
    double hz=0;
    int start=0,end=0;
};
static FILE* open_input(const PathChar* p){
#ifdef _WIN32
    return _wfopen(p,L"rb");
#else
    return fopen(p,"rb");
#endif
}
static Sample load_sample(const PathChar* name){
    Reader r{open_input(name)};
    check(r.f&&r.get<uint32_t>()==0x46464952);
    r.get<uint32_t>();check(r.get<uint32_t>()==0x45564157);
    int fmt=0,ch=0,rate=0,bits=0;
    for(int iter=0;iter<100;iter++){
        uint32_t tag=r.get<uint32_t>(),size=r.get<uint32_t>();
        check(size<32000000);
        long next=ftell(r.f)+long(size+(size%2));
        if(tag==0x20746d66){
            check(size>=16);
            fmt=r.get<uint16_t>();ch=r.get<uint16_t>();rate=r.get<int32_t>();
            r.get<uint32_t>();r.get<uint16_t>();bits=r.get<uint16_t>();
            if(fmt==65534&&size>=40){check(!fseek(r.f,8,SEEK_CUR));fmt=r.get<uint16_t>();}
        }
        if(tag==0x61746164){
            check((ch==1||ch==2)&&rate>=8000&&rate<=192000);
            check((fmt==1&&(bits==16||bits==24||bits==32))||(fmt==3&&bits==32));
            int len=int(size)/(bits/8*ch);
            check(len>=rate/12&&len<=rate*8);
            Vec x(len);
            for(double& v:x){
                for(int c=0;c<ch;c++){
                    if(fmt==3)v+=r.get<float>()/double(ch);
                    else {
                        uint32_t raw=0;
                        check(fread(&raw,1,bits/8,r.f)==size_t(bits/8));
                        v+=int32_t(raw<<(32-bits))/2147483648./ch;
                    }
                }
                check(isfinite(v)&&fabs(v)<16);
            }
            Sample s;
            s.x.resize(size_t(double(len)*SR/rate));
            for(size_t i=0;i<s.x.size();i++)s.x[i]=interp(x.data(),len,double(i)*rate/SR);
            return s;
        }
        check(!fseek(r.f,next,SEEK_SET));
    }
    throw std::runtime_error("WAV data not found");
}
static void detect(Sample& s){
    const int count=int(s.x.size());
    double best=-1;int lag=0,center=0;
    for(int a=0;a+2700<count;a+=882){
        double peak=0;int found=0;
        for(int k=48;k<=552;k++){
            double xy=0,xx=0,yy=0;
            for(int j=0;j<2048;j+=3){
                double u=s.x[a+j],v=s.x[a+j+k];
                xy+=u*v;xx+=u*u;yy+=v*v;
            }
            if(xx<.0001||yy<.0001)continue;
            double score=xy/sqrt(xx*yy)-.00015*k;
            if(score>peak){peak=score;found=k;}
        }
        if(peak>best){best=peak;lag=found;center=a+1024;}
    }
    if(best<.5||!lag)throw std::runtime_error("Unstable pitch: specify source Hz and vowel bounds");
    s.hz=double(SR)/lag;
    s.start=std::max(lag,center-5*lag);
    s.end=std::min(count-1-lag,center+10*lag);
}
static void sing(int argc,PathChar** argv){
    Reader score{open_input(argv[2])};check(score.f);
    std::vector<Sample> samples(argc-4);
    std::vector<float> out;
    char line[512];int count=0;
    while(fgets(line,sizeof(line),score.f)){
        if(line[0]=='#'||line[0]=='\n'||line[0]=='\r')continue;
        double t,d,g,hz=0,a=0,b=0;int key,note;
        int cols=sscanf(line,"%lf %lf %d %d %lf %lf %lf %lf",&t,&d,&note,&key,&g,&hz,&a,&b);
        check((cols==5||cols==8)&&key>=1&&key<=argc-4&&t>=0&&d>=32&&d<=60000&&t+d<=600000);
        check(note>=24&&note<=108&&g>0&&g<=2&&++count<=50000);
        Sample& s=samples[key-1];
        if(s.x.empty())s=load_sample(argv[3+key]);
        if(cols==8){
            check(hz>=55&&hz<=1200&&a>=0&&b>a&&b<=1000.*s.x.size()/SR+.1);
            s.hz=hz;s.start=int(a*SR/1000);s.end=int(b*SR/1000);
        }else if(!s.hz)detect(s);
        double step=SR/(440*exp2((note-69)/12.)),period=SR/s.hz;
        int len=int(round(d*SR/1000)),attack=std::min({s.start,len/4,2205});
        int offset=int(round(t*SR/1000));
        check(out.size()<=size_t(offset+1)&&s.end-s.start>2*period);
        double speed=std::clamp(pow(period/step,.61),.55,1.58);
        Vec rows;
        for(double c=attack-step;c<len+step;c+=step){
            double pos=ramp((c-attack)/(len-attack))*floor((s.end-s.start)/period-1);
            double mark=s.start+floor(pos)*period;
            rows.insert(rows.end(),{c,step*1.015,mark,mark+period,speed,speed,pos-floor(pos)});
        }
        Vec y(len),w(len);
        check(!mr_grains(s.x.data(),int(s.x.size()),rows.data(),int(rows.size()/7),y.data(),len,w.data(),nullptr,nullptr));
        double energy=0;
        for(int i=0;i<len;i++){
            if(i<attack){
                double f=ramp((attack-i)/176.);
                y[i]=y[i]*(1-f)+s.x[s.start-attack+i]*f;
            }
            y[i]*=ramp(i/160.)*ramp((len-1-i)/std::min(1000.,len*.16));
            energy+=y[i]*y[i];
        }
        check(energy>1e-10);
        double gain=g/std::sqrt(energy/len);
        out.resize(offset+len);
        for(int i=0;i<len;i++)out[offset+i]=float(y[i]*gain);
    }
    check(count>0);
    write_output(out,count,argv[3]);
}
