/* Standalone Android executable, invoked by the app, never loaded into ART. */
#include <jni.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <dlfcn.h>
#include <unistd.h>
#include <sys/prctl.h>
#include <signal.h>
#include <limits.h>
#include <pthread.h>

static char **args;
static int count;
static char home[PATH_MAX], libs[PATH_MAX], work[PATH_MAX], jarprop[PATH_MAX];
static void *start_vm(void *ignored) {
    const char *root=getenv("JAVA_HOME");
    if (!root || !*root) return (void*)1;
    char vm[PATH_MAX];
    snprintf(vm, sizeof(vm), "%s/lib/server/libjvm.so",root);
    void *lib=dlopen(vm,RTLD_NOW|RTLD_GLOBAL);
    if (!lib) { fprintf(stderr,"JVM library: %s\n",dlerror());return (void*)1; }
    typedef jint (*create_t)(JavaVM**,void**,void*);
    create_t create=(create_t)dlsym(lib,"JNI_CreateJavaVM");
    if(!create) return (void*)1;
    snprintf(home,sizeof(home),"-Djava.home=%s",root);
    snprintf(libs,sizeof(libs),"-Dsun.boot.library.path=%s/lib",root);
    snprintf(work,sizeof(work),"-Djava.io.tmpdir=%s",getenv("TMPDIR")?getenv("TMPDIR"):".");
    JavaVMOption opts[52]={0};
    int n=0, pos=1;
    opts[n++].optionString=home;
    opts[n++].optionString=libs;
    opts[n++].optionString=work;
    opts[n++].optionString="-Xms24m";
    opts[n++].optionString="-Xmx384m";
    opts[n++].optionString="-XX:+UseSerialGC";
    opts[n++].optionString="-XX:ActiveProcessorCount=3";
    opts[n++].optionString="-XX:-UsePerfData";
    opts[n++].optionString="-Dfile.encoding=UTF-8";
    opts[n++].optionString="-Djava.awt.headless=true";
    opts[n++].optionString="-Dio.netty.transport.noNative=true";
    opts[n++].optionString="-Dio.netty.noUnsafe=true";
    opts[n++].optionString="--enable-native-access=ALL-UNNAMED";
    while(pos<count && !strncmp(args[pos],"-D",2) && n<48)opts[n++].optionString=args[pos++];
    int version=(pos<count && (!strcmp(args[pos],"-version")||!strcmp(args[pos],"--version")));
    if(!version){
        if(pos+1>=count||strcmp(args[pos],"-jar")){fputs("Usage: java -version | java [-Dkey=value] -jar jar [args]\n",stderr);return (void*)1;}
        pos++;
        snprintf(jarprop,sizeof(jarprop),"-Djava.class.path=%s",args[pos]);
        opts[n++].optionString=jarprop;
    }
    JavaVMInitArgs init={0x00010008,n,opts,JNI_FALSE};
    JNIEnv *e=NULL; JavaVM *j=NULL;
    if(create(&j,(void**)&e,&init)!=JNI_OK||!e) return (void*)1;
    int bad=1;
    if(version){
        jclass sys=(*e)->FindClass(e,"java/lang/System");
        if(!sys) goto finish;
        jmethodID prop=(*e)->GetStaticMethodID(e,sys,"getProperty","(Ljava/lang/String;)Ljava/lang/String;");
        if(!prop) goto finish;
        jstring str=(*e)->CallStaticObjectMethod(e,sys,prop,(*e)->NewStringUTF(e,"java.version"));
        if(!str) goto finish;
        const char *s=(*e)->GetStringUTFChars(e,str,NULL);
        if(!s) goto finish;
        printf("OpenJDK %s · Termux / Restorer\n",s);
        (*e)->ReleaseStringUTFChars(e,str,s);
        bad=0;
    } else {
        jclass helper=(*e)->FindClass(e,"sun/launcher/LauncherHelper");
        if(!helper) goto finish;
        jmethodID load=(*e)->GetStaticMethodID(e,helper,"checkAndLoadMain","(ZILjava/lang/String;)Ljava/lang/Class;");
        if(!load)goto finish;
        jclass cls=(jclass)(*e)->CallStaticObjectMethod(e,helper,load,JNI_TRUE,2,(*e)->NewStringUTF(e,args[pos++]));
        if(!cls || (*e)->ExceptionCheck(e))goto finish;
        jmethodID mainfn=(*e)->GetStaticMethodID(e,cls,"main","([Ljava/lang/String;)V");
        if(!mainfn)goto finish;
        jobjectArray ar=(*e)->NewObjectArray(e,count-pos,(*e)->FindClass(e,"java/lang/String"),NULL);
        if(!ar)goto finish;
        for(int i=pos;i<count;i++) (*e)->SetObjectArrayElement(e,ar,i-pos,(*e)->NewStringUTF(e,args[i]));
        (*e)->CallStaticVoidMethod(e,cls,mainfn,ar);
        bad=(*e)->ExceptionCheck(e);
    }
finish:
    if((*e)->ExceptionCheck(e))(*e)->ExceptionDescribe(e);
    if(bad)exit(1);
    (*j)->DestroyJavaVM(j);
    return NULL;
}
int main(int argc,char **argv) {
    prctl(PR_SET_PDEATHSIG,SIGTERM,0,0,0);
    count=argc; args=argv;
    pthread_t t; pthread_attr_t attr;void *status=NULL;
    pthread_attr_init(&attr);
    pthread_attr_setstacksize(&attr,4*1024*1024);
    if(pthread_create(&t,&attr,start_vm,NULL))return 2;
    pthread_join(t,&status);
    return status?1:0;
}
