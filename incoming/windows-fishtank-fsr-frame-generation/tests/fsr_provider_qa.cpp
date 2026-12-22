// SPDX-License-Identifier: MIT
#include "fsr_display_plane_provider.h"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <vector>
using Image=std::vector<uint8_t>;
Image image(int w,int h,int offset){
 Image v(size_t(w)*h*4);for(int y=0;y<h;y++)for(int x=0;x<w;x++){
  float u=float(x-offset),z=float(y);size_t p=(size_t(y)*w+x)*4;
  v[p]=uint8_t(std::clamp(127.f+62.f*std::sin(u*.10f)+45.f*std::cos(z*.065f),0.f,255.f));
  v[p+1]=uint8_t(std::clamp(127.f+58.f*std::sin(u*.071f+z*.094f)+37.f*std::cos(u*.24f-z*.155f),0.f,255.f));
  v[p+2]=uint8_t(std::clamp(127.f+70.f*std::sin(u*.038f-z*.13f)+42.f*std::cos(u*.17f+z*.17f),0.f,255.f));v[p+3]=255;
 }return v;
}
double mae(const Image&a,const Image&b,int w,int h){
 if(a.size()!=b.size())return 999;double sum=0;uint64_t n=0;
 for(int y=32;y<h-32;y++)for(int x=32;x<w-32;x++)for(int c=0;c<3;c++){
  size_t p=(size_t(y)*w+x)*4+c;sum+=std::abs(int(a[p])-int(b[p]));++n;
 }return sum/n;
}
int wmain(int argc,wchar_t**argv){
 if(argc!=2){std::puts("usage: fsr_provider_qa.exe <absolute path containing official signed DX12 DLLs>");return 3;}
 FsrDisplayPlaneProvider provider;if(!provider.initialize(argv[1])){std::printf("init FAIL: %s\n",provider.error().c_str());return 1;}
 auto test=[&](int w,int h,int start,int end,float period){
  for(int i=start;i<end;++i){auto a=image(w,h,i*8),b=image(w,h,i*8+8),truth=image(w,h,i*8+4);auto ax=a,bx=b;Image out;
   auto t=std::chrono::steady_clock::now();bool generated=provider.generate(a.data(),b.data(),w,h,w*4,w*4,i==start,period,out);
   double ms=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-t).count();
   const double midpoint=mae(out,truth,w,h),prev=mae(out,a,w,h),curr=mae(out,b,w,h);
   bool ok=generated&&a==ax&&b==bx&&midpoint<std::min(prev,curr);
   std::printf("%dx%d pair %d generated=%d MAE %.3f vs %.3f/%.3f total %.3f ms %s\n",w,h,i,int(generated),midpoint,prev,curr,ms,ok?"PASS":"FAIL");
   if(!ok){std::printf("error: %s\n",provider.error().c_str());return false;}
  }return true;
 };
 if(!test(1280,720,0,5,1000.f/60.f)||provider.version()!="3.1.6")return 1;
 auto a=image(1280,720,40);Image out;
 if(provider.generate(a.data(),a.data(),1280,720,5120,5120,false,16.7f,out)||!out.empty())return 2;
 Image black(1280*720*4,0),white(1280*720*4,255);
 if(provider.generate(black.data(),white.data(),1280,720,5120,5120,false,16.7f,out)||!out.empty())return 2;

 // New extent and skipped anchor test reset/reprime.
 if(!test(640,360,20,23,1000.f/30.f)||!test(1280,720,50,52,1000.f/60.f))return 1;
 std::printf("Provider %s synthetic motion, cut, duplicate, resize and skipped anchor PASS\n",provider.version().c_str());
 return 0;
}
