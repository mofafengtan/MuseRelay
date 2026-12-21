// Ensemble view on an eighth-beat grid. Negative pitch denotes a rest.
static int ensemble(){
    int n,parts;
    if(scanf("%d%d",&n,&parts)!=2||parts<2||parts>32||n<=0||n>1500000)return 2;
    // Bounded pitch lanes, one signed byte per cell including rests.
    constexpr int limit=100000;
    unique_ptr<signed char[],decltype(&free)> storage(
        static_cast<signed char*>(malloc(size_t(parts)*limit)),free);
    if(!storage)return 2;
    signed char* grid[32];
    for(int j=0;j<parts;j++)grid[j]=storage.get()+j*limit;
    static int attacks[limit],activity[limit]; // one request per process
    int len=0;
    for(int i=0;i<n;i++){
        int k,p,a,b;
        if(scanf("%d%d%d%d",&k,&p,&a,&b)!=4||k<0||k>=parts||p<0||p>127||a<0||b<=a||b>100000)return 2;
        if(b>len){
            for(int j=0;j<parts;j++)fill(grid[j]+len,grid[j]+b,-1);
            len=b;
        }
        auto g=grid[k];
        attacks[a]++;
        for(int j=a;j<b;j++){
            if(g[j]<0)activity[j]++;
            g[j]=max(int(g[j]),p);
        }
    }
    int moments=0,pairs=0;
    Features harmony(12),texture(14),motif(12),motion(5);
    for(int i=0;i<len;i++){
        texture[min(activity[i],5)]+=1./len;
        if(attacks[i]){
            texture[6+min(4,attacks[i])-1]++;
            moments++;
        }
        int top=-1,low=128;
        for(int j=0;j<parts;j++){
            int p=grid[j][i];
            if(p<0)continue;
            top=max(top,p);low=min(low,p);
            for(int k=0;k<j;k++)if(grid[k][i]>=0){
                harmony[abs(p-grid[k][i])%12]++;
                pairs++;
            }
        }
        if(top>=0)texture[10]+=clip((top-low)/36.)/len;
        texture[11]+=(activity[i]!=0&&activity[i]==parts)/double(len);
        texture[12]+=(i&&activity[i]!=activity[i-1])/double(len);
        texture[13]+=min(1.,attacks[i]/double(parts))/len;
        if(i==0)continue;
        auto a=grid[0];auto b=grid[parts-1];
        if(min({a[i],a[i-1],b[i],b[i-1]})<0)continue;
        int x=a[i]-a[i-1],y=b[i]-b[i-1];
        if(x||y)motion[!x?0:!y?1:x*y<0?2:x==y?3:4]++;
    }
    double changes=0;
    for(double x:motion)changes+=x;
    for(double& x:motion)x/=max(1.,changes);
    for(double& x:harmony)x/=max(1,pairs);
    for(int i=6;i<10;i++)texture[i]/=max(1,moments);
    for(int k=0;k<6;k++){
        int lag=8<<k,valid=0;
        for(int part=0;part<parts;part++)for(int i=lag+1;i<len;i++){
            auto g=grid[part];
            if(min({g[i],g[i-1],g[i-lag],g[i-lag-1]})<0||g[i]==g[i-1])continue;
            valid++;
            if(g[i-lag]!=g[i-lag-1])motif[k]++;
            if(g[i]-g[i-1]==g[i-lag]-g[i-lag-1])motif[k+6]++;
        }
        motif[k]/=max(1,valid);motif[k+6]/=max(1,valid);
    }
    printf("{\"harmony\":");emit(harmony);printf(",\"texture\":");emit(texture);
    printf(",\"motif\":");emit(motif);printf(",\"motion\":");emit(motion);puts("}");
    return 0;
}
