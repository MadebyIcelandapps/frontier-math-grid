// Direct local search for two-color R(5,5) witnesses. C++17, offline.
#include <algorithm>
#include <array>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <limits>
#include <random>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <vector>
using U = uint64_t;
using G = std::array<U,43>;
int low(U b) { return __builtin_ctzll(b); }
U bit(int i) { return U{1} << i; }

struct Search {
    int n;
    U full;
    std::mt19937_64 rng;
    G graph[2]{};
    std::vector<U> bad;
    std::unordered_map<U,size_t> where;

    Search(int n_, U seed): n(n_), full(bit(n)-1), rng(seed) {}
    // Rejection sampling makes bounded RNG draws independent of STL distributions.
    U draw(U n) {
        U x, bound = (U(0)-n)%n;
        do { x=rng(); } while(x<bound);
        return x%n;
    }
    void set_edge(int i,int j,int c) {
        graph[c][i]|=bit(j); graph[c][j]|=bit(i);
        graph[c^1][i]&=~bit(j); graph[c^1][j]&=~bit(i);
    }
    int color(int i,int j) const { return !!(graph[1][i]&bit(j)); }
    void add(U s) { if(!where.emplace(s,bad.size()).second) throw std::logic_error("dup"); bad.push_back(s); }
    void remove(U s) {
        auto it=where.find(s);
        if(it==where.end()) throw std::logic_error("missing");
        size_t i=it->second;
        if(i+1<bad.size()) { bad[i]=bad.back(); where.at(bad[i])=i; }
        where.erase(it); bad.pop_back();
    }
    template<class F> static void cliques(const G& g,U v,int k,U chosen,F& f) {
        if(k==1) { while(v){U b=v&(-v); v^=b; f(chosen|b);} return; }
        while(__builtin_popcountll(v)>=k) {
            int i=low(v); v&=v-1;
            cliques(g,v&g[i],k-1,chosen|bit(i),f);
        }
    }
    void init(const std::string& core, int perturb) {
        for(int j=0;j<n;++j) for(int i=0;i<j;++i) set_edge(i,j,draw(2));
        if(!core.empty()){
            if(core.size()!=145 || core[0]!='i') throw std::runtime_error("expected graph6 order 42");
            for(char ch:core) if(ch<63||ch>126) throw std::runtime_error("bad graph6 char");
            int k=0;
            for(int j=0;j<42;++j) for(int i=0;i<j;++i,++k)
                set_edge(i,j,((core[1+k/6]-63)>>(5-k%6))&1);
            // Disturb the known core so success at 42 must be recovered by the search.
            std::vector<std::pair<int,int>> edges;
            for(int j=1;j<42;++j) for(int i=0;i<j;++i) edges.emplace_back(i,j);
            for(int q=0;q<perturb;++q) {
                std::swap(edges[q],edges[q+draw(edges.size()-q)]);
                auto [i,j]=edges[q]; set_edge(i,j,color(i,j)^1);
            }
        }
        auto a=[&](U s){add(s);}; for(auto& g:graph) cliques(g,full,5,0,a);
    }
    static int triangles(const G& g,U v) {
        int total=0;
        while(v){
            int i=low(v); v&=v-1;
            U w=v&g[i];
            while(w){int j=low(w); w&=w-1; total+=__builtin_popcountll(w&g[j]);}
        }
        return total;
    }
    int delta(int i,int j) const {
        int c=color(i,j);
        auto count=[&](int k){return triangles(graph[k],graph[k][i]&graph[k][j]);};
        return count(c^1)-count(c);
    }
    void flip(int i,int j){
        int c=color(i,j); U pair=bit(i)|bit(j);
        auto rm=[&](U s){remove(s);}; auto ad=[&](U s){add(s);};
        cliques(graph[c],graph[c][i]&graph[c][j],3,pair,rm);
        cliques(graph[c^1],graph[c^1][i]&graph[c^1][j],3,pair,ad);
        set_edge(i,j,c^1);
    }
    std::string encode() {
        std::string s(1,char(63+n));
        int k=0,ch=0;
        for(int j=1;j<n;++j) for(int i=0;i<j;++i){
            ch=(ch<<1)|color(i,j);
            if(++k==6){s+=char(63+ch); k=0; ch=0;}
        }
        if(k) s+=char(63+(ch<<(6-k)));
        return s;
    }
    void run(int steps,int noise,int initial_perturb,const std::string& init_name,U seed) {
        const int initial=bad.size();
        int best=initial, at=0, performed=0; std::string witness=encode();
        for(int step=1;step<=steps && best>0;++step) {
            performed=step;
            U b=bad[draw(bad.size())]; std::array<std::pair<int,int>,10> cand;
            int k=0;
            for(U v=b;v;){int i=low(v);v&=v-1; for(U w=v;w;w&=w-1)cand[k++]={i,low(w)};}
            int pick=0;
            if(draw(100)<U(noise)) pick=draw(10);
            else {
                int d=std::numeric_limits<int>::max(), ties=0;
                for(int j=0;j<10;++j) {
                    auto [x,y]=cand[j]; int z=delta(x,y);
                    if(z<d){d=z;ties=1;pick=j;}
                    else if(z==d && draw(++ties)==0) pick=j;
                }
            }
            auto [x,y]=cand[pick]; flip(x,y);
            if(int(bad.size())<best){best=bad.size(); at=step; witness=encode();}
        }
        std::cout << "{\"schema\":\"fmgrid-direct-v1\",\"n\":"<<n<<",\"seed\":\""<<seed
                  <<"\",\"steps\":"<<steps<<",\"performed\":"<<performed<<",\"noise_pct\":"<<noise
                  <<",\"init\":\""<<init_name<<"\",\"perturb\":"<<initial_perturb<<",\"initial_bad\":"<<initial
                  <<",\"best_bad\":"<<best<<",\"best_at\":"<<at<<",\"graph6\":\"";
        for(char ch:witness){if(ch=='\\')std::cout<<'\\'; std::cout<<ch;}
        std::cout<<"\"}\n";
    }
};
int main(int argc,char** argv){
    try{
        if(argc!=6 && argc!=7) throw std::runtime_error("usage: search n seed steps noise_pct perturb [exoo42.g6]");
        int n=std::stoi(argv[1]), steps=std::stoi(argv[3]), noise=std::stoi(argv[4]), perturb=std::stoi(argv[5]);
        U seed=std::stoull(argv[2]); std::string core;
        if(n<5||n>43||steps<0||steps>10000000||noise<0||noise>100||perturb<0||perturb>861)
            throw std::runtime_error("argument out of range");
        if(argc==7){std::ifstream f(argv[6]); if(n<42||!(f>>core))throw std::runtime_error("cannot read 42-core");}
        else if(perturb!=0) throw std::runtime_error("perturb requires a core");
        Search s(n,seed); s.init(core,perturb); s.run(steps,noise,perturb,core.empty()?"random":"core42",seed);
    }catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 2;}
}
