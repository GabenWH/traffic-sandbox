// Stream the Census PPMF unit CSV from stdin. Retain only block/size counts.
#include <algorithm>
#include <array>
#include <charconv>
#include <cstdint>
#include <iostream>
#include <map>
#include <stdexcept>
#include <string>
#include <string_view>

int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    std::string line;
    std::getline(std::cin,line);
    if (line.find("RTYPE,GQTYPE,TEN,VACS,HHSIZE,")!=0 ||
        line.find(",HH_STATUS,TABBLKST,TABBLKCOU,TABTRACTCE,TABBLK,")==std::string::npos)
        throw std::runtime_error("Unexpected PPMF unit layout");
    std::map<std::pair<std::string,int>,int> counts;
    while (std::getline(std::cin,line)) {
        if (line.empty() || line[0]!='2') continue; // Housing unit, including vacant units.
        std::array<std::string_view,26> cols;
        const char* start=line.data();
        const char* end=start+line.size();
        for (auto& col:cols) {
            const char* next=std::find(start,end,',');
            if(next==end) throw std::runtime_error("Incomplete PPMF row");
            col={start,static_cast<size_t>(next-start)};
            start=next+1;
        }
        if(cols[22]!="36") continue;
        auto county=cols[23];
        if(county!="005" && county!="047" && county!="061" && county!="081" && county!="085") continue;
        int size=-1;
        auto conversion=std::from_chars(cols[4].begin(),cols[4].end(),size);
        if(conversion.ec!=std::errc() || conversion.ptr!=cols[4].end() || size<0 ||
           (size==0)!=(cols[3]!="0")) throw std::runtime_error("Invalid housing occupancy");
        std::string geoid="36";
        geoid+=county; geoid+=cols[24]; geoid+=cols[25];
        ++counts[{geoid,size}];
    }
    std::cout<<"block,occupants,units\n";
    for(const auto& [key,count]:counts)
        std::cout<<key.first<<','<<key.second<<','<<count<<'\n';
    return counts.empty()?1:0;
}
