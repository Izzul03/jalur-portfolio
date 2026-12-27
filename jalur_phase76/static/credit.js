"use strict";
(()=>{
 const vectorCaption=I.magIllustration;
 const art={
   magIllustration:["ILLUSTRATION FROM 2023 PHOTO","ILUSTRASI DARIPADA FOTO 2023"],
   photoCredit:["AI-stylized adaptation of Khairil Yusof (Kaerumy), 2023 · CC BY 4.0","Adaptasi gaya AI daripada foto Khairil Yusof (Kaerumy), 2023 · CC BY 4.0"],
   photoSource:["Source ↗","Sumber ↗"],photoLicense:["Licence ↗","Lesen ↗"],
   photoCaution:["Decorative illustration, not a map or current conditions.","Ilustrasi hiasan, bukan peta atau keadaan semasa."]
 };
 const archival={
   magIllustration:["ARCHIVAL PHOTOGRAPH · 6 NOV 2023","FOTO ARKIB · 6 NOV 2023"],
   photoCredit:["Photograph: Khairil Yusof (Kaerumy), CC BY 4.0, 2023","Foto: Khairil Yusof (Kaerumy), CC BY 4.0, 2023"],
   photoSource:art.photoSource,photoLicense:art.photoLicense,
   photoCaution:["Archival photograph, not current operating conditions.","Foto arkib, bukan keadaan operasi semasa."]
 };
 Object.assign(I,art);
 const photo=$("archival-rail-photo");
 let stage=0;
 function fallback(){
   if(stage===0){
     stage=1;Object.assign(I,archival);photo.width=1280;photo.height=853;photo.src="/photo-assets/rapidkl-kl-sentral.jpg";translate();
   }else if(stage===1){
     stage=2;I.magIllustration=vectorCaption;$("rail-photo-credit").hidden=true;photo.removeAttribute("id");photo.width=900;photo.height=530;photo.src="/magazine-assets/station.svg";translate();
   }
 }
 photo.addEventListener("error",fallback);
 if(photo.complete&&!photo.naturalWidth)fallback();else translate();
})();
