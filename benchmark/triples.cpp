#include <array>
#include <bitset>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <string>
using namespace std;
constexpr int N=42,M=861;
using U=uint64_t;
constexpr U FULL=(1ULL<<N)-1;
using Graph=array<U,N>;
bool clique(const Graph& g,U v,int need){
  if (need==1) return v!=0;
  while(__builtin_popcountll(v)>=need){
    int i=__builtin_ctzll(v); v&=v-1;
    if(clique(g,v&g[i],need-1)) return true;
  }
  return false;
}
bool bad(const Graph& g){
  if(clique(g,FULL,5)) return true;
  Graph h;
  for(int i=0;i<N;i++) h[i]=FULL^g[i]^(1ULL<<i);
  return clique(h,FULL,5);
}
int main(){
  string s; cin>>s;
  if(s.size()!=145 || s[0]-63!=N) throw runtime_error("bad graph6 header");
  int k=0, id[N][N]={}; array<pair<int,int>,M> E;
  for(int i=0;i<N;i++)for(int j=i+1;j<N;j++){id[i][j]=k; E[k++]={i,j};}
  Graph g={};
  auto flip=[&](int x){auto [i,j]=E[x];g[i]^=1ULL<<j;g[j]^=1ULL<<i;};
  k=0;
  for(int j=0;j<N;j++)for(int i=0;i<j;i++,k++)
    if(((s[1+k/6]-63)>>(5-k%6))&1) flip(id[i][j]);
  if(bad(g)) throw runtime_error("seed invalid");
  // First nearly-monochromatic five-set per edge: necessary, not sufficient.
  array<bitset<M>,M> allow;
  array<bool,M> seen={};
  for(int a=0;a<N;a++) for(int b=a+1;b<N;b++) for(int c=b+1;c<N;c++)
  for(int d=c+1;d<N;d++) for(int e=d+1;e<N;e++){
    int v[5]={a,b,c,d,e}, es[10], p=0, ones=0, zero=-1, one=-1;
    for(int i=0;i<5;i++)for(int j=i+1;j<5;j++){
      int x=id[v[i]][v[j]]; es[p++]=x;
      if((g[v[i]]>>v[j])&1){ones++;one=x;}else zero=x;
    }
    int x=ones==1?one:ones==9?zero:-1;
    if(x>=0 && !seen[x]){seen[x]=true;for(int y:es)if(y!=x)allow[x].set(y);}
  }
  auto ok=[&](int a,int b,int c){return !seen[a]||allow[a][b]||allow[a][c];};
  long total=0, tested=0, good=0;
  for(int a=0;a<M;a++)for(int b=a+1;b<M;b++)for(int c=b+1;c<M;c++){
    total++;
    if(!ok(a,b,c)||!ok(b,a,c)||!ok(c,a,b))continue;
    tested++;
    flip(a);flip(b);flip(c);
    if(!bad(g)){cout<<a<<','<<b<<','<<c<<'\n';good++;}
    flip(c);flip(b);flip(a);
  }
  cerr<<total<<" triples; "<<tested<<" direct clique checks; "<<good<<" survivors\n";
}
