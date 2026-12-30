package studio;

import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.core.RegistryAccess;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.nbt.*;
import net.minecraft.world.item.*;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.entity.ChestBlockEntity;
import net.minecraft.world.level.storage.TagValueOutput;
import net.minecraft.util.ProblemReporter;
import java.util.*;

public class VanillaCheck {
    static void check(boolean ok){if(!ok)throw new AssertionError();}
    public static void main(String[] args)throws Exception {
        SharedConstants.tryDetectVersion();
        net.minecraft.server.Bootstrap.bootStrap();
        var m=SharedConstants.class.getMethod("getCurrentVersion");
        check(m.getReturnType().getMethod("id").invoke(m.invoke(null)).equals(args[0]));
        check(Capture.GAME.equals(args[0]));
        var registry=RegistryAccess.fromRegistryOfRegistries(BuiltInRegistries.REGISTRY);
        var stacks=new ArrayList<>(Collections.nCopies(54,ItemStack.EMPTY));
        // Standalone test JVM, no datapack reload. Supply a minimal item component fixture.
        Items.EMERALD.builtInRegistryHolder().bindComponents(net.minecraft.core.component.DataComponentMap.builder()
            .set(net.minecraft.core.component.DataComponents.MAX_STACK_SIZE,64).build());
        var stack=new ItemStack(Items.EMERALD,17);
        stacks.set(45,stack);
        check(VisibleData.encode(stacks,0,27,registry).isEmpty());
        var list=VisibleData.encode(stacks,27,54,registry);
        CompoundTag saved=(CompoundTag)list.get(0);
        check(saved.getIntOr("Slot",-1)==18 && saved.getIntOr("count",-1)==17);
        var barrel=Blocks.BARREL.defaultBlockState();
        check(VisibleData.sameContainer(barrel,barrel.cycle(net.minecraft.world.level.block.BarrelBlock.OPEN)));
        check(!VisibleData.sameContainer(barrel,Blocks.CHEST.defaultBlockState()));
        var chest=new ChestBlockEntity(new BlockPos(-1,64,0),Blocks.CHEST.defaultBlockState());
        chest.setItem(18,stack);
        var tag=chest.saveWithFullMetadata(registry);
        check(tag.getIntOr("x",0)==-1 && tag.getStringOr("id","").equals("minecraft:chest"));
        check(tag.get("Items").equals(list));
        check(TagValueOutput.createWithContext(ProblemReporter.DISCARDING,registry)!=null);
        net.minecraft.client.DebugQueryHandler.class.getMethod("queryEntityTag",int.class,java.util.function.Consumer.class);
        net.minecraft.client.DebugQueryHandler.class.getMethod("queryBlockEntityTag",BlockPos.class,java.util.function.Consumer.class);
        check(net.minecraft.server.permissions.Permissions.COMMANDS_GAMEMASTER!=null);
        System.out.println("PASS "+Capture.GAME+" "+Capture.VERSION+" "+tag);
    }
}
