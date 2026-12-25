#include <cstring>
extern "C" int modavdOwnedQaReceiver(int,char**);
int main(int argc,char**argv){if(argc!=5||std::strcmp(argv[1],"--receiver"))return 2;return modavdOwnedQaReceiver(argc,argv);}
