// MuseRelay 0.9. Adapted from Kumi (MIT, notices/Kumi.md). No runtime allocation.
#include <math.h>
#include <stdint.h>
#ifdef _WIN32
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C"
#endif
static double clip(double x,double a,double b){return x<a?a:x>b?b:x;}
static double dot(const double*a,const double*b,int n){double s=0;for(int j=0;j<n;j++)s+=a[j]*b[j];return s;}
static void unit(double*a,int n){double d=sqrt(dot(a,a,n));if(d>0)for(int j=0;j<n;j++)a[j]/=d;}
struct RNG{
 uint32_t seed;
 double draw(){seed=1664525u*seed+1013904223u;return (seed+.5)/4294967296.;}
 double normal(){return sqrt(-2*log(draw()))*cos(6.283185307179586*draw());}
};
API void groups(double*x,int n,int d,int k,int*out,double*c){
 RNG r{1802857833};int count[32]={};
 for(int i=0;i<n;i++)unit(x+i*d,d);
 auto nearest=[&](double*p,int m){int b=0;for(int j=1;j<m;j++)if(dot(p,c+j*d,d)>dot(p,c+b*d,d))b=j;return b;};
 for(int j=0;j<k;j++){
  int b=int(r.draw()*n);double far=-1;
  if(j)for(int i=0;i<n;i++){double*p=x+i*d;double gap=1-dot(p,c+nearest(p,j)*d,d);if(gap>far){far=gap;b=i;}}
  for(int t=0;t<d;t++)c[j*d+t]=x[b*d+t];
 }
 for(int it=0;it<40;it++){
  for(int i=0;i<n&&i<1024;i++){double*p=x+int(r.draw()*n)*d;int b=nearest(p,k);double*q=c+b*d;double w=1./++count[b];for(int t=0;t<d;t++)q[t]+=w*(p[t]-q[t]);}
  for(int j=0;j<k;j++)unit(c+j*d,d);
 }
 for(int i=0;i<n;i++)out[i]=nearest(x+i*d,k);
}
// Fit shared sixteenth positions. Time in seconds, velocity in score units.
API void groove(double*x,int n,double*y,int m,double step,int slots,double amount){
 double sums[2][48][3]={};
 for(int a=0;a<2;a++)for(int i=0;i<(a?m:n);i++){
  double*p=(a?y:x)+4*i;long long b=llround(p[0]/step);auto&s=sums[a][b%slots];
  s[0]+=p[0]-b*step;s[1]+=p[3];s[2]++;
 }
 for(int i=0;i<n;i++){double*p=x+4*i;int j=llround(p[0]/step)%slots;auto&a=sums[0][j];auto&b=sums[1][j];
  if(b[2]){p[0]=fmax(0,p[0]+amount*(b[0]/b[2]-a[0]/a[2]));p[3]=clip(p[3]+amount*(b[1]/b[2]-a[1]/a[2]),.001,3);}
 }
}
API double home(double*x,double*y,int n,double goal,double slope,double lo,double hi){
 int l=-1,h=-1;
 for(int i=0;i<n;i++){
  if(y[i]<goal&&(l<0||y[i]>y[l]))l=i;
  if(y[i]>=goal&&(h<0||y[i]<y[h]))h=i;
 }
 if(l>=0&&h>=0)return clip(x[l]+(goal-y[l])*(x[h]-x[l])/(y[h]-y[l]),lo,hi);
 int i=n-1;
 if(i&&fabs(x[i]-x[i-1])>1e-9&&fabs(y[i]-y[i-1])>1e-9)slope=(y[i]-y[i-1])/(x[i]-x[i-1]);
 double w=hi-lo;
 return clip(x[i]+(fabs(slope)>1e-8?clip((goal-y[i])/slope,-w*.5,w*.5):w/8),lo,hi);
}
API int screen(double*x,int n,int w){
 int b=0;double best=-1e300;
 for(int i=0;i+w<=n;i++){double score=0;for(int j=i;j<i+w;j++)score+=x[j]/w+(j>i?fabs(x[j]-x[j-1]):0);
 if(score>best){best=score;b=i;}}
 return b;
}
// Full covariance adaptation using Cholesky sampling, rank-mu and rank-one updates.
typedef double (*Eval)(double*);
API double search(int n,int rounds,unsigned seed,double*best,Eval eval){
 RNG rng{seed}; double cost=eval(best),m[16],C[16][16]={},pc[16]={},ps[16]={},sigma=.21;
 int size=4+int(3*log(n)),mu=size/2;
 double w[16],sum=0;
 for(int i=0;i<mu;i++){w[i]=log(mu+.5)-log(i+1.);sum+=w[i];}
 for(int i=0;i<mu;i++)w[i]/=sum;
 double eff=1/dot(w,w,mu),cs=(eff+2)/(n+eff+5),cc=(4+eff/n)/(n+4+2*eff/n);
 double c1=2/(pow(n+1.3,2)+eff),cm=fmin(1-c1,2*(eff-2+1/eff)/(pow(n+2.,2)+eff));
 for(int i=0;i<n;i++){m[i]=best[i];C[i][i]=1;}
 for(int g=0;g<rounds;g++){
  double L[16][16]={},p[16][16],loss[16];int order[16];
  for(int i=0;i<n;i++)for(int j=0;j<=i;j++){double v=C[i][j]-dot(L[i],L[j],j);L[i][j]=i==j?sqrt(fmax(v,1e-12)):v/L[j][j];}
  for(int a=0;a<size;a++){
   double z[16];for(int i=0;i<n;i++){z[i]=rng.normal();p[a][i]=clip(m[i]+sigma*dot(L[i],z,i+1),0,1);}
   loss[a]=eval(p[a]);if(loss[a]<cost){cost=loss[a];for(int i=0;i<n;i++)best[i]=p[a][i];}
   int b=a;while(b&&loss[order[b-1]]>loss[a]){order[b]=order[b-1];b--;}order[b]=a;
  }
  if(loss[order[mu-1]]>=1e12){sigma*=.55;continue;}
  double delta[16]={},z[16]={};
  for(int i=0;i<n;i++){
   for(int b=0;b<mu;b++)delta[i]+=w[b]*(p[order[b]][i]-m[i])/sigma;
   z[i]=(delta[i]-dot(L[i],z,i))/L[i][i];
   ps[i]=(1-cs)*ps[i]+sqrt(cs*(2-cs)*eff)*z[i];
   pc[i]=(1-cc)*pc[i]+sqrt(cc*(2-cc)*eff)*delta[i];
  }
  for(int i=0;i<n;i++)for(int j=0;j<=i;j++){
   double v=(1-c1-cm)*C[i][j]+c1*pc[i]*pc[j];
   for(int b=0;b<mu;b++){auto q=p[order[b]];v+=cm*w[b]*(q[i]-m[i])*(q[j]-m[j])/(sigma*sigma);}
   C[i][j]=v;
  }
  for(int i=0;i<n;i++)m[i]+=sigma*delta[i];
  sigma=clip(sigma*exp(cs/(1+cs)*(sqrt(dot(ps,ps,n)/n)-1)),1e-6,.5);
 }
 return cost;
}
API double predict(double*p,int n,double here,double actual,double aim){
 double at=p[1];
 for(int j=1;j<n;j++){
  auto a=p+2*j-2;
  at=a[1]+clip((here-a[0])/(a[2]-a[0]),0,1)*(a[3]-a[1]);
  if(a[2]>=here)break;
 }
 double want=aim-actual+at,best=p[0],error=fabs(p[1]-want),dist=1e300;
 for(int j=1;j<n;j++){
  auto a=p+2*j-2;
  if((want-a[1])*(want-a[3])<=0){
   double x=a[1]==a[3]?(a[0]+a[2])/2:a[0]+(want-a[1])*(a[2]-a[0])/(a[3]-a[1]);
   if(fabs(x-here)<dist){dist=fabs(x-here);best=x;}
  }else if(dist==1e300&&fabs(a[3]-want)<error){error=fabs(a[3]-want);best=a[2];}
 }
 return best;
}
// Parallel proposal families, each retaining its own elite. Scores are losses.
API void evolve(int n,int rounds,unsigned seed,double*x,int k,Eval eval){
 RNG rng{seed};double score[8],sigma[8];
 for(int j=0;j<k;j++){score[j]=eval(x+j*n);sigma[j]=.2;}
 for(int g=0;g<rounds;g++)for(int j=0;j<k;j++){
  double z[16];auto p=x+n*j;auto other=x+n*int(rng.draw()*k);
  for(int i=0;i<n;i++)z[i]=clip((rng.draw()<.2?other[i]:p[i])+rng.normal()*sigma[j],0,1);
  double v=eval(z);
  if(v<score[j]){score[j]=v;for(int i=0;i<n;i++)p[i]=z[i];sigma[j]=fmin(.5,sigma[j]*1.25);}
  else sigma[j]*=.8;
 }
}
// Diagnostic peaking EQ fit. Never applied to the rendered voice.
API void bell(double*a,int n,double sr,double*out){
 double best=0;for(int i=0;i<n;i++)best+=a[2*i+1]*a[2*i+1];
 for(int b=0;b<n;b++)for(double q=.5;q<=4;q*=2){
  double db=clip(a[2*b+1],-6,6),A=pow(10.,db/40),w=6.283185307179586*a[2*b]/sr;
  double alpha=sin(w)/(2*q),err=0;
  for(int i=0;i<n;i++){
   double t=6.283185307179586*a[2*i]/sr,u=cos(t)-cos(w),v=alpha*sin(t);
   double response=10*log10((u*u+v*v*A*A)/(u*u+v*v/(A*A)));
   double gap=response-a[2*i+1];err+=gap*gap;
  }
  if(err<best){best=err;out[0]=a[2*b];out[1]=db;out[2]=q;}
 }
}
API double interpeak(float*audio,int frames,int channels){
 double best=0,coef[4][12];const double pi=3.141592653589793;
 for(int p=0;p<4;p++)for(int t=0;t<12;t++){
  double x=t-5.-p*.25;
  coef[p][t]=(x==0?1:sin(pi*x)/(pi*x))*(.5+.5*cos(pi*x/6));
 }
 for(int ch=0;ch<channels;ch++){
  double ring[24]={};
  for(int i=0;i<frames+11;i++){
   int j=11-i%12;
   ring[j]=ring[j+12]=i<frames?audio[i*channels+ch]:0;
   best=fmax(best,fabs(ring[j]));
   for(int p=1;p<4;p++)best=fmax(best,fabs(dot(ring+j,coef[p],12)));
  }
 }
 return best;
}
