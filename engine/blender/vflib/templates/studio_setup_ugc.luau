--!nocheck
--[[
	Velum Forge - generated Roblox UGC Accessory Studio setup for "__ASSET__" (vflib/export.py:export_roblox_ugc).
	DO NOT EDIT BY HAND: re-export from Blender instead.

	1. Import __ASSET__.fbx with the 3D Importer (File Dimensions: Studs) into Workspace.
	2. Select the imported Model or Handle MeshPart.
	3. Paste this file into the Command Bar and press Enter. Re-running is safe.

	Upload the 1024x1024 PNGs in textures/ and paste their rbxassetid:// IDs into TEXTURE_IDS below.
]]
local TEXTURE_IDS = {
	Color = "", -- rbxassetid://...  (__ASSET__ ColorMap 1024x1024 PNG)
	Normal = "", -- rbxassetid://...  (__ASSET__ NormalMap OpenGL PNG)
	Roughness = "", -- rbxassetid://...  (__ASSET__ RoughnessMap PNG)
	Metalness = "", -- rbxassetid://...  (__ASSET__ MetalnessMap PNG)
}

local HttpService = game:GetService("HttpService")
local Selection = game:GetService("Selection")
local ChangeHistoryService = game:GetService("ChangeHistoryService")

local M = HttpService:JSONDecode([==[
__MANIFEST__
]==])

local function v3(t)
	return Vector3.new(t[1], t[2], t[3])
end

local sel = Selection:Get()[1]
assert(sel, "[vflib-ugc] Select the imported " .. M.asset .. " Model, Accessory, or Handle MeshPart first")

local handle: MeshPart? = nil
local wrapperContainer: Instance? = nil
if sel:IsA("MeshPart") then
	handle = sel
	if sel.Parent and (sel.Parent:IsA("Model") or sel.Parent:IsA("Accessory")) then
		wrapperContainer = sel.Parent
	end
else
	wrapperContainer = sel
	local found = sel:FindFirstChild("Handle", true)
	if found and found:IsA("MeshPart") then
		handle = found
	else
		handle = sel:FindFirstChildWhichIsA("MeshPart", true)
	end
end
assert(handle and handle:IsA("MeshPart"), "[vflib-ugc] Could not locate Handle MeshPart inside selection")

local recording = ChangeHistoryService:TryBeginRecording("vflib ugc setup " .. M.asset)

local parentTarget = (wrapperContainer and wrapperContainer.Parent) or handle.Parent or workspace
local accessory: Accessory
if wrapperContainer and wrapperContainer:IsA("Accessory") then
	accessory = wrapperContainer
else
	accessory = Instance.new("Accessory")
	accessory.Name = M.asset
	accessory.Parent = parentTarget
end

pcall(function()
	accessory.AccessoryType = Enum.AccessoryType[M.accessory_type or "__ACCESSORY_TYPE__"]
end)

handle.Name = "Handle"
handle.Anchored = false
handle.Locked = false
handle.CanCollide = false
handle.CanTouch = false
handle.CanQuery = false
handle.Massless = true
handle.CastShadow = true
pcall(function()
	handle.CollisionFidelity = Enum.CollisionFidelity.Box
	handle.RenderFidelity = Enum.RenderFidelity.Precise
end)
handle.Parent = accessory

-- Remove old generated SurfaceAppearance / Attachments on re-run
for _, child in handle:GetChildren() do
	if child:GetAttribute("vfUgcGenerated") then
		child:Destroy()
	elseif child:IsA("Attachment") and child.Name == (M.attachment and M.attachment.name or "__ATTACHMENT__") then
		child:Destroy()
	end
end

-- Canonical Attachment (exact offset from MeshPart bounding-box center in Roblox studs)
local attInfo = M.attachment or {}
local attName = attInfo.name or "__ATTACHMENT__"
local attOffset = if attInfo.offset_from_handle_center then v3(attInfo.offset_from_handle_center) else Vector3.zero
local attLook = if attInfo.look then v3(attInfo.look) else Vector3.new(0, 0, -1)
local attUp = if attInfo.up then v3(attInfo.up) else Vector3.yAxis

local att = Instance.new("Attachment")
att.Name = attName
att:SetAttribute("vfUgcGenerated", true)
att.CFrame = CFrame.lookAt(attOffset, attOffset + attLook, attUp)
att.Parent = handle

-- SurfaceAppearance 1024x1024 PBR maps
if TEXTURE_IDS.Color ~= "" then
	for _, oldSA in handle:GetChildren() do
		if oldSA:IsA("SurfaceAppearance") then
			oldSA:Destroy()
		end
	end
	local sa = Instance.new("SurfaceAppearance")
	sa:SetAttribute("vfUgcGenerated", true)
	sa.AlphaMode = Enum.AlphaMode.Opaque
	pcall(function()
		sa.ColorMap = TEXTURE_IDS.Color
		if TEXTURE_IDS.Normal ~= "" then
			sa.NormalMap = TEXTURE_IDS.Normal
		end
		if TEXTURE_IDS.Roughness ~= "" then
			sa.RoughnessMap = TEXTURE_IDS.Roughness
		end
		if TEXTURE_IDS.Metalness ~= "" then
			sa.MetalnessMap = TEXTURE_IDS.Metalness
		end
	end)
	sa.Parent = handle
	handle.TextureID = ""
end

-- Clean up temporary Model wrapper left by 3D Importer if it is now empty
if wrapperContainer and wrapperContainer ~= accessory and wrapperContainer:IsA("Model") and #wrapperContainer:GetChildren() == 0 then
	wrapperContainer:Destroy()
end

accessory:SetAttribute("vfUgcCategory", M.ugc_type or "hat")
accessory:SetAttribute("vfUgcScaleMode", M.scale_mode or "normal")
accessory:SetAttribute("vfUgcTris", M.tris or 0)

Selection:Set({ accessory })

if recording then
	ChangeHistoryService:FinishRecording(recording, Enum.FinishRecordingOperation.Commit)
end

print(
	("[vflib-ugc] %s ready (%s, %s, %d tris, attachment=%s)"):format(
		accessory.Name,
		tostring(M.ugc_type),
		tostring(M.scale_mode),
		tonumber(M.tris or 0),
		attName
	)
)
