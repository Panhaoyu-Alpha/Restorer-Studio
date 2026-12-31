package io.litematica.restorer;

import android.net.Uri;
import android.os.Environment;
import android.provider.DocumentsContract;
import java.util.Locale;
import java.util.regex.Pattern;

/** Translate only the documented SAF layouts we can map to JVM arguments.
 * This never opens private storage, queries _data, or guesses a path from a label.
 */
final class LauncherDocuments {
    private LauncherDocuments(){}
    private static final String PROVIDER=".document.provider";
    private static final String EXTERNAL="com.android.externalstorage.documents";
    private static final String DOWNLOADS="com.android.providers.downloads.documents";
    private static final Pattern SEGMENT=Pattern.compile("[\\p{L}\\p{M}\\p{N}._-]+");

    private static boolean launcher(String pkg){
        for(String known:Launchers.BASE)
            if(known.equals(pkg)||(known+".debug").equals(pkg))return true;
        return false;
    }
    static Uri initial(String pkg,boolean saves){
        if(!launcher(pkg))return null;
        String id=pkg+"/android_data/files/.minecraft"+(saves?"/saves":"");
        return DocumentsContract.buildDocumentUri(pkg+PROVIDER,id);
    }

    // SAF has already given the caller a URI for its own export. The launcher,
    // not this app, will open that file. The volume may belong to a work profile.
    @SuppressWarnings("deprecation")
    static String jarPath(Uri uri,String pkg){
        if(!launcher(pkg)||uri==null||!"content".equals(uri.getScheme())
                ||uri.getEncodedQuery()!=null||uri.getEncodedFragment()!=null)return null;
        String encoded=uri.getEncodedPath();
        if(encoded==null||!encoded.startsWith("/document/")||encoded.indexOf('/',10)>=0)return null;
        String id;
        try{id=DocumentsContract.getDocumentId(uri);}
        catch(IllegalArgumentException invalid){return null;}
        if(id==null||id.length()>4096)return null;
        String authority=uri.getAuthority();
        String root=Environment.getExternalStorageDirectory().getAbsolutePath();
        String appFiles="Android/data/"+pkg+"/files/";
        String relative;
        if((pkg+PROVIDER).equals(authority)){
            String prefix=pkg+"/android_data/files/";
            if(!id.startsWith(prefix))return null;
            relative=appFiles+id.substring(prefix.length());
        }else if(EXTERNAL.equals(authority)&&id.startsWith("primary:")){
            relative=id.substring("primary:".length());
            if(relative.regionMatches(true,0,"Android/",0,8)&&!relative.startsWith(appFiles))return null;
        }else if(DOWNLOADS.equals(authority)&&id.startsWith("raw:"+root+"/Download/")){
            relative=id.substring(("raw:"+root+"/").length());
        }else return null;

        String[] parts=relative.split("/",-1);
        for(String part:parts){
            if(part.length()>255||".".equals(part)||"..".equals(part)||!SEGMENT.matcher(part).matches())return null;
        }
        String name=parts[parts.length-1];
        if(name.length()<=4||!name.toLowerCase(Locale.ROOT).endsWith(".jar"))return null;
        return root+"/"+relative;
    }
}
